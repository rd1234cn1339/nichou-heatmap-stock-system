#ifndef PY_RUNTIME_H
#define PY_RUNTIME_H
#import <Foundation/Foundation.h>

/// 启动内嵌 Python：初始化解释器、sys.path 指向 app/python + app/engine，然后 import 并启动
/// 本地行情引擎（监听 127.0.0.1:8765，阻塞运行）。**必须在后台线程调用**；同一时刻只允许一次。
/// 返回值：0=已启动并跑起来；2=初始化/导入失败（可重试，CPython 允许再次初始化）；3=已启动过。
int PyRuntimeStart(void);

/// 请求 Python 引擎停止（线程安全，置标志并尽量 shutdown）。
void PyRuntimeRequestStop(void);

/// 最近一次启动/运行错误（供 UI 展示）
NSString * _Nullable PyRuntimeLastError(void);

/// 最近一次启动阶段的诊断信息（python 版本、sys.path、监听地址等）
NSString * _Nullable PyRuntimeLastInfo(void);

/// Python 是否已成功进入引擎运行态
BOOL PyRuntimeIsRunning(void);

/// 引擎实际监听的端口（8765 被占时引擎会顺延到 8766..8774，启动后取这个值去探测）
int PyRuntimeListenPort(void);

#endif
