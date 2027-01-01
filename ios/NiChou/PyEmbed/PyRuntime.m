#import "PyRuntime.h"
#import <Python/Python.h>
#import <Foundation/Foundation.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/*
 * iOS 内嵌 CPython 3.15 启动器（2027-01-01 重构）
 *
 * 真机「failed to read thread state」根因：
 *   CPython 3.15 的 Py_InitializeFromConfig -> pyinit_core() 在
 *   runtime->core_initialized 已为真时会走 pyinit_core_reconfigure()，
 *   它调用 _PyThreadState_GET()，要求「调用线程」已附着 PyThreadState。
 *   旧实现把初始化放在 Swift Task.detached（协作线程池，线程可切换），
 *   首次初始化成功 core 但在 import/start_engine 失败后没有 Finalize，
 *   Swift 又在同一进程第二次调 Py_InitializeFromConfig，落到别的线程上，
 *   于是 _PyThreadState_GET() 返回 NULL -> "failed to read thread state"，
 *   并且把首次真实错误覆盖掉，用户看到的总是这个误导性报错。
 *
 * 修复口径（语义等价 + 线程亲和）：
 *   1) 全部 Python C API 只在一条专用常驻 NSThread（nichou-python）上执行，
 *      不依赖 Swift 并发线程池的线程亲和性；
 *   2) 一个 App 进程内 Py_InitializeFromConfig 最多调用一次；后续重试只
 *      在同一线程恢复已有 GIL（PyEval_RestoreThread / PyGILState_Ensure），
 *      绝不重复初始化 -> 永不进入 pyinit_core_reconfigure；
 *   3) 首次错误写入 g_first_err 并追加落盘 py_runtime.log，重试不会覆盖；
 *   4) 成功后 PyEval_SaveThread() 释放 GIL，交给后台 engine HTTP 线程。
 */

static volatile int g_started = 0;      // 已成功进入引擎运行态
static volatile int g_launching = 0;    // 启动流程进行中（防重入）
static int g_pre_done = 0;              // Py_PreInitialize 已执行
static int g_init_called = 0;           // Py_InitializeFromConfig 本进程已调用（最多一次）
static int g_core_ready = 0;            // Python core 已初始化，允许通过 GIL 重试后续步骤
static PyThreadState *g_saved_tstate = NULL; // 已调用 PyEval_SaveThread 的线程状态
static int g_gil_ensured = 0;           // 通过 PyGILState_Ensure 取得的 GIL
static PyGILState_STATE g_gil_state = PyGILState_UNLOCKED;

static char g_err[2048] = {0};          // 最近一次错误（供 Swift 展示）
static char g_first_err[1024] = {0};    // 首次真实错误（不被后续重试覆盖）
static char g_init_err[1024] = {0};     // 初始化阶段错误
static char g_info[4096] = {0};
static int g_port = 8765;               // 引擎实际监听端口

// 专用工作线程与任务同步
static NSCondition *g_cond = nil;
static int g_worker_started = 0;
static int g_stop_worker = 0;
static int g_task_seq = 0;
static int g_handled_seq = 0;
static int g_worker_rc = 2;

static void write_stage(const char *fmt, ...);

static void set_err(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(g_err, sizeof(g_err), fmt, ap);
    va_end(ap);
    if (g_first_err[0] == 0) {
        snprintf(g_first_err, sizeof(g_first_err), "%s", g_err);
    }
    NSLog(@"[PyRuntime] ERROR: %s", g_err);
    write_stage("PyRuntime ERROR: %s", g_err);
}

static void set_info(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(g_info, sizeof(g_info), fmt, ap);
    va_end(ap);
}

/// 阶段快照：覆盖写 stage.txt（兼容 CrashLog），同时追加写 py_runtime.log 保留完整链路。
static void write_stage(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    char line[1024];
    vsnprintf(line, sizeof(line), fmt, ap);
    va_end(ap);
    NSLog(@"[PyRuntime] stage: %s", line);
    NSArray *dirs = NSSearchPathForDirectoriesInDomains(NSApplicationSupportDirectory, NSUserDomainMask, YES);
    if (dirs.count == 0) return;
    NSString *dir = [[dirs firstObject] stringByAppendingPathComponent:@"nichou"];
    [[NSFileManager defaultManager] createDirectoryAtPath:dir withIntermediateDirectories:YES attributes:nil error:nil];
    NSString *stagePath = [dir stringByAppendingPathComponent:@"stage.txt"];
    NSString *logPath = [dir stringByAppendingPathComponent:@"py_runtime.log"];
    NSDateFormatter *df = [[NSDateFormatter alloc] init];
    df.dateFormat = @"HH:mm:ss";
    // line 为 UTF-8 C 字符串，必须用 stringWithUTF8String：%s 会按系统默认编码解释导致中文乱码
    NSString *lineText = [NSString stringWithUTF8String:line] ?: [NSString stringWithCString:line encoding:NSASCIIStringEncoding];
    NSString *text = [NSString stringWithFormat:@"[%@] %@\n", [df stringFromDate:[NSDate date]], lineText];
    [text writeToFile:stagePath atomically:NO encoding:NSUTF8StringEncoding error:nil];
    NSFileHandle *fh = [NSFileHandle fileHandleForWritingAtPath:logPath];
    if (fh) {
        [fh seekToEndOfFile];
        [fh writeData:[text dataUsingEncoding:NSUTF8StringEncoding]];
        [fh closeFile];
    } else {
        [text writeToFile:logPath atomically:NO encoding:NSUTF8StringEncoding error:nil];
    }
}

static void add_path(const char *p) {
    PyObject *sys = PyImport_ImportModule("sys");
    if (!sys) return;
    PyObject *pl = PyObject_GetAttrString(sys, "path");
    if (pl) {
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

/// 在专用线程上恢复 GIL：core 已初始化但此前已释放 GIL 时调用；绝不重复 Py_InitializeFromConfig。
static int attach_existing_interpreter(void) {
    if (g_saved_tstate) {
        PyEval_RestoreThread(g_saved_tstate);
        g_saved_tstate = NULL;
        g_gil_ensured = 0;
        write_stage("PyRuntime: 用 PyEval_RestoreThread 恢复已有线程状态");
        return 0;
    }
    if (PyGILState_Check()) {
        write_stage("PyRuntime: 当前线程已持有 GIL");
        return 0;
    }
    g_gil_state = PyGILState_Ensure();
    g_gil_ensured = 1;
    write_stage("PyRuntime: 用 PyGILState_Ensure 附着已有解释器");
    return 0;
}

/// 实际启动逻辑；只允许在 nichou-python 专用线程执行，调用时目标线程持有 GIL。
static int py_start_on_worker(void) {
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

        if (!g_pre_done) {
            PyPreConfig pre;
            PyPreConfig_InitIsolatedConfig(&pre);
            pre.utf8_mode = 1;
            if (PyStatus_Exception(Py_PreInitialize(&pre))) {
                set_err("Py_PreInitialize 失败");
                goto done;
            }
            g_pre_done = 1;
        }

        if (!g_core_ready) {
            if (g_init_called) {
                // 本进程已调用过一次 Py_InitializeFromConfig 且未成功：绝不二次调用，
                // 否则 CPython 3.15 会进 pyinit_core_reconfigure 报 "failed to read thread state"。
                set_err("解释器初始化失败（本进程不重复初始化）: %s",
                        g_init_err[0] ? g_init_err : "未知原因，请重启 App");
                goto done;
            }
            g_init_called = 1;

            PyConfig cfg;
            PyConfig_InitIsolatedConfig(&cfg);
            cfg.buffered_stdio = 0;
            cfg.write_bytecode = 0;
            // iOS 内嵌：不安装信号处理器 —— Python 的信号处理会接管 SIGINT/SIGTERM。
            cfg.install_signal_handlers = 0;
            cfg.parse_argv = 0;
            cfg.isolated = 0;
            cfg.user_site_directory = 0;

            // iOS 上必须显式给 program_name：CPython 默认从 argv[0] 推导，argv 为空会崩。
            write_stage("PyRuntime: PyConfig 配置（program_name/home/argv）");
            NSString *prog = [NSString stringWithFormat:@"%@/python/nichou", res];
            PyStatus st = PyConfig_SetBytesString(&cfg, &cfg.program_name, [prog fileSystemRepresentation]);
            if (PyStatus_Exception(st)) {
                set_err("设置 program_name 失败: %s", st.err_msg ? st.err_msg : "?");
                snprintf(g_init_err, sizeof(g_init_err), "%s", g_err);
                PyConfig_Clear(&cfg);
                goto done;
            }

            wchar_t *wh = Py_DecodeLocale([pyHome UTF8String], NULL);
            st = PyConfig_SetString(&cfg, &cfg.home, wh);
            PyMem_RawFree(wh);
            if (PyStatus_Exception(st)) {
                set_err("设置 python home 失败: %s", st.err_msg ? st.err_msg : "?");
                snprintf(g_init_err, sizeof(g_init_err), "%s", g_err);
                PyConfig_Clear(&cfg);
                goto done;
            }
            char *argv0_bytes[1] = { (char *)[prog fileSystemRepresentation] };
            st = PyConfig_SetBytesArgv(&cfg, 1, argv0_bytes);
            if (PyStatus_Exception(st)) {
                set_err("设置 argv 失败: %s", st.err_msg ? st.err_msg : "?");
                snprintf(g_init_err, sizeof(g_init_err), "%s", g_err);
                PyConfig_Clear(&cfg);
                goto done;
            }

            write_stage("PyRuntime: 调用 Py_InitializeFromConfig（本进程首次且唯一一次）");
            st = Py_InitializeFromConfig(&cfg);
            PyConfig_Clear(&cfg);
            if (PyStatus_Exception(st)) {
                set_err("解释器初始化失败: %s", st.err_msg ? st.err_msg : "?");
                snprintf(g_init_err, sizeof(g_init_err), "%s", g_err);
                // 若 core 实际已起，保存线程状态以便后续同线程安全重试；否则放弃本进程初始化。
                if (Py_IsInitialized()) {
                    g_core_ready = 1;
                    g_saved_tstate = PyEval_SaveThread();
                }
                goto done;
            }
            g_core_ready = 1;
            write_stage("PyRuntime: 解释器已初始化");

            // 自定义 sys.path：lib-dynload → stdlib → python/lib → app/engine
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
        } else {
            // core 已就绪（上次失败在 import/start_engine）：同线程恢复 GIL 后重试
            attach_existing_interpreter();
        }

        write_stage("PyRuntime: 开始 import engine");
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
        // start_engine(wait=False) 只启动后台 Python 线程；本线程须释放 GIL，
        // 否则后台 HTTP 线程永远拿不到 GIL（端口 LISTEN 但无响应）。
        g_saved_tstate = PyEval_SaveThread();
        g_gil_ensured = 0;
    }
done:
    // 失败时保留当前 GIL 状态（不 Finalize），下次在同一专用线程 attach_existing_interpreter 重试。
    return rc;
}

@interface _PyRuntimeWorker : NSObject
- (void)run;
@end

@implementation _PyRuntimeWorker
- (void)run {
    [[NSThread currentThread] setName:@"nichou-python"];
    @autoreleasepool {
        while (!g_stop_worker) {
            [g_cond lock];
            while (g_handled_seq == g_task_seq && !g_stop_worker) {
                [g_cond wait];
            }
            if (g_stop_worker) { [g_cond unlock]; break; }
            int seq = g_task_seq;
            [g_cond unlock];

            @autoreleasepool { g_worker_rc = py_start_on_worker(); }

            [g_cond lock];
            g_handled_seq = seq;
            [g_cond broadcast];
            [g_cond unlock];
        }
    }
}
@end

int PyRuntimeStart(void) {
    if (g_started) return 3;
    if (__sync_lock_test_and_set(&g_launching, 1)) return 3;

    if (!g_cond) g_cond = [[NSCondition alloc] init];
    [g_cond lock];
    if (!g_worker_started) {
        g_worker_started = 1;
        _PyRuntimeWorker *worker = [[_PyRuntimeWorker alloc] init];
        [NSThread detachNewThreadSelector:@selector(run) toTarget:worker withObject:nil];
    }
    int seq = ++g_task_seq;
    [g_cond broadcast];

    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:90];
    while (g_handled_seq < seq && !g_stop_worker) {
        if (![g_cond waitUntilDate:deadline]) {
            set_err("内嵌引擎初始化超时（90 秒）");
            g_worker_rc = 2;
            break;
        }
    }
    int rc = g_worker_rc;
    [g_cond unlock];

    __sync_lock_release(&g_launching);
    return rc;
}

void PyRuntimeRequestStop(void) {
    g_started = 0;
    if (g_cond) {
        [g_cond lock];
        g_stop_worker = 1;
        [g_cond broadcast];
        [g_cond unlock];
    }
}

NSString *PyRuntimeLastError(void) {
    // 若后续重试产生误导性错误（如旧版 thread state），始终回报首次真实错误。
    const char *p = g_first_err[0] ? g_first_err : g_err;
    return p[0] ? [NSString stringWithUTF8String:p] : nil;
}

NSString *PyRuntimeLastInfo(void) {
    return g_info[0] ? [NSString stringWithUTF8String:g_info] : nil;
}

BOOL PyRuntimeIsRunning(void) { return g_started != 0; }

int PyRuntimeListenPort(void) { return g_port; }
