#import "PyRuntime.h"
#import <Python/Python.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static volatile int g_started = 0;   // 已成功进入引擎运行态
static volatile int g_launching = 0; // 启动流程进行中（防重入）
static char g_err[1024] = {0};
static char g_info[4096] = {0};
static int g_port = 8765;            // 引擎实际监听端口（8765 被占时会顺延到 8766..8774）
static PyThreadState *g_saved_tstate = NULL; // PyEval_SaveThread() 返回值；本线程已释放 GIL，不再碰 Python API

static void set_err(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(g_err, sizeof(g_err), fmt, ap);
    va_end(ap);
    NSLog(@"[PyRuntime] ERROR: %s", g_err);
}

static void set_info(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(g_info, sizeof(g_info), fmt, ap);
    va_end(ap);
}


// 阶段快照写到 Application Support/nichou/stage.txt（与 Swift 的 CrashLog 同路径），
// 崩在 Python 内部时信号处理函数后续读取；不依赖 syslog 是否可见。
static void write_stage(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    char line[512];
    vsnprintf(line, sizeof(line), fmt, ap);
    va_end(ap);
    NSLog(@"[PyRuntime] stage: %s", line);
    NSArray *dirs = NSSearchPathForDirectoriesInDomains(NSApplicationSupportDirectory, NSUserDomainMask, YES);
    if (dirs.count == 0) return;
    NSString *dir = [[dirs firstObject] stringByAppendingPathComponent:@"nichou"];
    [[NSFileManager defaultManager] createDirectoryAtPath:dir withIntermediateDirectories:YES attributes:nil error:nil];
    NSString *path = [dir stringByAppendingPathComponent:@"stage.txt"];
    NSString *text = [NSString stringWithFormat:@"%s\n", line];
    [text writeToFile:path atomically:NO encoding:NSUTF8StringEncoding error:nil];
}

static void add_path(const char *p) {
        PyObject *sys = PyImport_ImportModule("sys");
        if (!sys) return;
        PyObject *pl = PyObject_GetAttrString(sys, "path");    if (pl) {
        PyObject *s = PyUnicode_FromString(p);
        if (s) { PyList_Insert(pl, 0, s); Py_DECREF(s); }
        Py_DECREF(pl);
    }
    Py_DECREF(sys);
}

/// 取 Python 异常摘要（类型: 消息）到 buf，并清掉异常。
static void take_py_error(char *buf, size_t n) {
    if (buf[0] == 0) snprintf(buf, n, "python error");
    PyObject *ptype = NULL, *pvalue = NULL, *ptb = NULL;
    PyErr_Fetch(&ptype, &pvalue, &ptb);
    PyErr_NormalizeException(&ptype, &pvalue, &ptb);
    if (pvalue) {
        PyObject *s = PyObject_Str(pvalue);
        if (s) {
            const char *cs = PyUnicode_AsUTF8(s);
            const char *tn = (ptype && PyType_Check(ptype)) ? ((PyTypeObject *)ptype)->tp_name : "Error";
            snprintf(buf, n, "%s: %s", tn ? tn : "Error", cs ? cs : "");
            Py_DECREF(s);
        }
        Py_DECREF(pvalue);
    }
    Py_XDECREF(ptype);
    Py_XDECREF(ptb);
}

int PyRuntimeStart(void) {
    if (g_started) return 3;
    if (__sync_lock_test_and_set(&g_launching, 1)) return 3;
    g_err[0] = 0;
    int rc = 2;
    @autoreleasepool {
        NSString *res = [[NSBundle mainBundle] resourcePath];
        NSString *pyHome = [NSString stringWithFormat:@"%@/python", res];
        NSString *enginePath = [NSString stringWithFormat:@"%@/engine", res];
        NSString *pyCode = [NSString stringWithFormat:@"%@/engine", res];
        NSLog(@"[PyRuntime] res=%@", res);
        NSLog(@"[PyRuntime] pyHome exists=%d engine exists=%d",
              (int)[[NSFileManager defaultManager] fileExistsAtPath:pyHome],
              (int)[[NSFileManager defaultManager] fileExistsAtPath:enginePath]);
        NSString *dbg = [NSString stringWithFormat:@"%@/python/lib/python3.15", res];
        NSLog(@"[PyRuntime] stdlib exists=%d", (int)[[NSFileManager defaultManager] fileExistsAtPath:dbg]);

        // 上次启动失败（PyConfig_Clear 后 CPython 允许重新 Py_InitializeFromConfig）
        PyPreConfig pre;
        PyPreConfig_InitIsolatedConfig(&pre);
        pre.utf8_mode = 1;
        if (PyStatus_Exception(Py_PreInitialize(&pre))) {
            set_err("Py_PreInitialize 失败");
            goto done;
        }

        PyConfig cfg;
        PyConfig_InitIsolatedConfig(&cfg);
        cfg.buffered_stdio = 0;
        cfg.write_bytecode = 0;
        // iOS 内嵌：不安装信号处理器 —— Python 的信号处理会接管 SIGINT/SIGTERM，
        // 在 App 里被系统发 SIGTERM（退后台、内存回收）时会被错误拦截或干扰前后台切换。
        cfg.install_signal_handlers = 0;
        cfg.parse_argv = 0;
        cfg.isolated = 0;
        cfg.user_site_directory = 0;

        // iOS 上必须显式给 program_name：CPython 默认会从 argv[0] 推导 program_name，
        // argv 为空时在真机上初始化阶段直接崩溃（闪退根因之一）。
        // program_name 用包内 python 目录（Home）即可满足 _ios_support 的路径拼接。
        write_stage("PyRuntime: PyConfig 配置（program_name/home/argv）");
        NSString *prog = [NSString stringWithFormat:@"%@/python/nichou", res];
        PyStatus st = PyConfig_SetBytesString(&cfg, &cfg.program_name, [prog fileSystemRepresentation]);
        if (PyStatus_Exception(st)) {
            set_err("设置 program_name 失败: %s", st.err_msg ? st.err_msg : "?");
            PyConfig_Clear(&cfg);
            goto done;
        }

        wchar_t *wh = Py_DecodeLocale([pyHome UTF8String], NULL);
        st = PyConfig_SetString(&cfg, &cfg.home, wh);
        PyMem_RawFree(wh);
        if (PyStatus_Exception(st)) {
            set_err("设置 python home 失败: %s", st.err_msg ? st.err_msg : "?");
            PyConfig_Clear(&cfg);
            goto done;
        }
        // argv[0] 用 program_name 的值，至少保证 argv 非空；parse_argv=0 不解析参数
        char *argv0_bytes[1] = { (char *)[prog fileSystemRepresentation] };
        st = PyConfig_SetBytesArgv(&cfg, 1, argv0_bytes);
        if (PyStatus_Exception(st)) {
            set_err("设置 argv 失败: %s", st.err_msg ? st.err_msg : "?");
            PyConfig_Clear(&cfg);
            goto done;
        }

        write_stage("PyRuntime: 调用 Py_InitializeFromConfig");
        st = Py_InitializeFromConfig(&cfg);
        PyConfig_Clear(&cfg);
        if (PyStatus_Exception(st)) {
            set_err("解释器初始化失败: %s", st.err_msg ? st.err_msg : "?");
            goto done;
        }

        // 自定义 sys.path：python/lib/python3.15（标准库）→ lib-dynload（.fwork 占位，真机扩展在
        // Frameworks/<mod>.framework）→ python/lib → app/engine（内嵌引擎包 engine/）
        NSString *dyn = [NSString stringWithFormat:@"%@/lib/python3.15/lib-dynload", pyHome];
        NSString *std = [NSString stringWithFormat:@"%@/lib/python3.15", pyHome];
        NSString *lib = [NSString stringWithFormat:@"%@/lib", pyHome];
        add_path([dyn UTF8String]);
        add_path([std UTF8String]);
        add_path([lib UTF8String]);
        add_path([pyCode UTF8String]);

        PyRun_SimpleString(
            "import sys\n"
            "print('[nichou] python', sys.version.split()[0], 'platform', sys.platform, flush=True)\n"
            "print('[nichou] sys.path', sys.path[:5], flush=True)\n");

        write_stage("PyRuntime: 解释器已初始化，开始 import engine");
        PyObject *mod = PyImport_ImportModule("engine");
        if (!mod) {
            char e[600] = {0};
            PyErr_Print();
            take_py_error(e, sizeof(e));
            set_err("导入内嵌引擎失败: %s", e);
            goto done;
        }
        PyObject *fn = PyObject_GetAttrString(mod, "start_engine");
        if (!fn || !PyCallable_Check(fn)) {
            Py_XDECREF(fn);
            Py_DECREF(mod);
            set_err("内嵌引擎缺少 start_engine()");
            goto done;
        }
        // 监听端口：优先 8765（与 Swift 默认地址一致），占用时引擎内部自动顺延 8766..8774；
        // start_engine() 立即返回 (host, chosen_port)，这里把实际端口记到 g_port 供 Swift 探测
        write_stage("PyRuntime: 调用 engine.start_engine()");
        PyObject *r = PyObject_CallNoArgs(fn);
        Py_XDECREF(fn);
        if (!r) {
            Py_DECREF(mod);
            char e[600] = {0};
            PyErr_Print();
            take_py_error(e, sizeof(e));
            set_err("内嵌引擎启动失败: %s", e);
            goto done;
        }
        PyObject *s = PyObject_Str(r);
        const char *cs = s ? PyUnicode_AsUTF8(s) : NULL;
        set_info("engine started: %s (port=%d)", cs ? cs : "?", g_port);
        Py_XDECREF(s);
        // 直接解析 start_engine() 的返回值 ("host", port)
        if (PyTuple_Check(r) && PyTuple_Size(r) >= 2) {
            PyObject *pi = PyTuple_GetItem(r, 1);
            if (pi) {
                long p = PyLong_AsLong(pi);
                if (p > 0 && p < 65536) g_port = (int)p;
                if (PyErr_Occurred()) PyErr_Clear();
            }
        }
        Py_DECREF(r);
        Py_DECREF(mod);
        g_started = 1;
        rc = 0;
        write_stage("PyRuntime: start_engine 返回 %s, port=%d", cs ? cs : "?", g_port);
        // 关键：start_engine(wait=False) 只是 t.start() 后立即返回，真正的 serve_forever
        // 在后台 Python 线程里跑；而调用本函数的线程（Swift Task.detached 线程）此刻仍持有 GIL，
        // 不释放的话后台线程永远拿不到 GIL → 端口 LISTEN 但无响应 → Swift 探测超时。
        // 这里释放 GIL（之后本线程不再调用任何 Python API；LastError/ListenPort 只读 C 缓冲）。
        g_saved_tstate = PyEval_SaveThread();
    }
done:
    __sync_lock_release(&g_launching);
    return rc;
}

void PyRuntimeRequestStop(void) {
    g_started = 0;
}

NSString *PyRuntimeLastError(void) {
    return g_err[0] ? [NSString stringWithUTF8String:g_err] : nil;
}

NSString *PyRuntimeLastInfo(void) {
    return g_info[0] ? [NSString stringWithUTF8String:g_info] : nil;
}

BOOL PyRuntimeIsRunning(void) { return g_started != 0; }

int PyRuntimeListenPort(void) { return g_port; }
