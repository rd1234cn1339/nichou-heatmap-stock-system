"""筹码峰 · 内嵌行情引擎

随 App 打包的纯 Python（标准库）行情服务，进程内启动后监听 127.0.0.1，
接口与 Mac 版 watchlist_server.py 的 /api/state、/api/heatmap、/api/quote、
/api/kline 等保持同一口径（字段名、中文键、数值单位完全一致），iOS 端
SwiftUI 代码按原地址 http://127.0.0.1:8765 访问即可，不需要电脑开服务。

模块划分：
  constants.py  常量（指数条、同花顺映射、字段口径）
  netutil.py    极简 HTTPS 客户端（直连 + 失败走系统代理）+ 缓存
  ths.py        同花顺 v6 实时快照 / 分时 / 日K
  tencent.py    腾讯批量行情 / 前复权日K / 3 日涨幅
  eastmoney.py  东方财富全市场涨跌家数
  store.py      自选清单（种子数据 + 用户增删，落 ~/Library/Application Support）
  market.py     对外数据函数（heatmap / quote / kline / lookup / items）
  server.py     HTTP 路由（ThreadingHTTPServer，仅监听回环地址）

入口：python -c "import engine; engine.start_engine()"
"""

__all__ = ["start_engine", "main", "__version__"]
# 客户端统一版本号（唯一真源）：桌面端 package.json、iOS Info.plist / MARKETING_VERSION、
# 页面「关于」与 GitHub Release 标签均须与此一致，由 scripts/bump_version.sh 一并更新。
__version__ = "1.0.4"


def start_engine(host: str = "0.0.0.0", port: int = 8765, wait: bool = False):
    """启动内嵌行情服务（默认后台线程运行并立即返回，供 PyRuntimeStart 调用）。

    默认监听 0.0.0.0（局域网可访问；本机 127.0.0.1 / localhost 同样可用）。
    端口被占用时自动顺延 8766..8774；返回实际 (host, port)。
    任何异常都被捕获并打印到 stderr，不往调用方（C 线程）抛——iOS 内嵌线程里
    未捕获异常会触发 Py_FatalError → abort → App 闪退。
    """
    try:
        from .server import serve  # 局部导入：避免 import engine 时就拉起标准库线程相关模块

        return serve(host=host, port=port, wait=wait)
    except BaseException as e:  # noqa: BLE001
        try:
            import sys

            sys.stderr.write(f"[engine] start_engine failed: {type(e).__name__}: {e}\n")
            sys.stderr.flush()
        except Exception:
            pass
        raise


def last_listen():
    """最近一次实际监听的 (host, port)（端口顺延时用来取真实端口），未启动则 None。"""
    from .server import last_listen as _ll

    return _ll()


def main(argv=None) -> None:
    """桌面调试入口：python -m engine [--port 8765] [--host 127.0.0.1] [--selftest]"""
    import argparse
    import sys

    ap = argparse.ArgumentParser(description="筹码峰内嵌行情引擎（桌面调试）")
    ap.add_argument("--host", default="0.0.0.0", help="监听地址，默认 0.0.0.0（局域网可访问；只想本机访问用 127.0.0.1）")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--selftest", action="store_true", help="不监听端口，只自检关键依赖与数据源")
    args = ap.parse_args(argv)
    if args.selftest:
        from .selftest import run_selftest

        sys.exit(0 if run_selftest() else 1)
    start_engine(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
