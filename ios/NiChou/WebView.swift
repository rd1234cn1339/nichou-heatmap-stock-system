import SwiftUI
import WebKit

// MARK: - 网页版容器（WKWebView）
/// 承载内嵌引擎托管的完整网页版（新版 UI：7 指标 / 筹码分布 / 回测 / AI 解读 / 离线资料 / 设置），
/// 与 Mac 版浏览器打开 http://127.0.0.1:8765/ 看到的页面完全一致。
struct WebContainer: UIViewRepresentable {
    let url: URL
    /// 每次变化（点刷新）时重新加载
    var reloadToken: Int = 0
    var onFinish: ((Bool) -> Void)? = nil

    func makeCoordinator() -> Cord { Cord(onFinish: onFinish) }

    func makeUIView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        cfg.allowsInlineMediaPlayback = true
        cfg.defaultWebpagePreferences.allowsContentJavaScript = true
        // 网页全量清单里的行情 JSON 较大，给足够内存
        cfg.websiteDataStore = .default()
        let wv = WKWebView(frame: .zero, configuration: cfg)
        wv.navigationDelegate = context.coordinator
        wv.uiDelegate = context.coordinator
        wv.allowsBackForwardNavigationGestures = true
        wv.scrollView.keyboardDismissMode = .onDrag
        wv.scrollView.contentInsetAdjustmentBehavior = .never
        wv.backgroundColor = UIColor(red: 0.043, green: 0.051, blue: 0.047, alpha: 1)
        wv.isOpaque = false
        if #available(iOS 16.4, *) {
            #if DEBUG
            wv.isInspectable = true
            #endif
        }
        context.coordinator.webView = wv
        wv.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 30))
        return wv
    }

    func updateUIView(_ wv: WKWebView, context: Context) {
        let cur = wv.url?.absoluteString ?? ""
        let want = url.absoluteString
        if cur != want {
            wv.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 30))
            return
        }
        if reloadToken != context.coordinator.lastToken {
            context.coordinator.lastToken = reloadToken
            wv.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 30))
        }
    }

    final class Cord: NSObject, WKNavigationDelegate, WKUIDelegate {
        let onFinish: ((Bool) -> Void)?
        weak var webView: WKWebView?
        var lastToken = 0
        init(onFinish: ((Bool) -> Void)?) { self.onFinish = onFinish }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            onFinish?(true)
        }
        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            onFinish?(false)
        }
        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            onFinish?(false)
        }
        // 允许 target=_blank / window.open 在当前 WebView 内打开（回测报告等内部跳转）
        func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                     for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            if let u = navigationAction.request.url { webView.load(URLRequest(url: u)) }
            return nil
        }
    }
}

// MARK: - 网页版入口（全屏 sheet）
struct WebViewer: View {
    @EnvironmentObject var m: AppModel
    @Environment(\.dismiss) private var dismiss
    @State private var path: String = "/"
    @State private var token: Int = 0
    @State private var loading = true
    @State private var failed = false
    @State private var needStart = false

    private var base: String {
        if case .ready(let b) = m.engine { return b }
        return m.base
    }
    private var url: URL? { URL(string: base + path) }

    var body: some View {
        ZStack {
            Color(hex: 0x0B0D0C).ignoresSafeArea()
            VStack(spacing: 0) {
                bar
                ZStack {
                    if let u = url, !needStart {
                        WebContainer(url: u, reloadToken: token) { ok in
                            DispatchQueue.main.async {
                                loading = false
                                failed = !ok
                            }
                        }
                        .ignoresSafeArea(edges: .bottom)
                    } else {
                        VStack(spacing: 10) {
                            if case .failed(let why) = m.engine {
                                Text("内嵌引擎启动失败：\(why)").font(.system(size: 12)).foregroundStyle(.red)
                            } else {
                                ProgressView().tint(Color(hex: 0xFFE127))
                                Text("内嵌行情引擎启动中…").font(.system(size: 12)).foregroundStyle(Pal.sub)
                            }
                        }
                    }
                    if loading && !needStart && !failed {
                        ProgressView().tint(Color(hex: 0xFFE127))
                    }
                    if failed && !needStart {
                        VStack(spacing: 8) {
                            Text("网页加载失败：\(base)\(path)").font(.system(size: 12)).foregroundStyle(Pal.text)
                            Text("请确认内嵌引擎已就绪（回到首页查看顶部状态）").font(.system(size: 11)).foregroundStyle(Pal.sub)
                            Button("重试") { loading = true; failed = false; token += 1 }
                                .buttonStyle(TopBtn())
                        }
                        .padding(14)
                        .background(RoundedRectangle(cornerRadius: 10).fill(Pal.panel))
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .onAppear { needStart = needEngineStart() }
        .onChange(of: m.engine) { st in
            if case .ready = st { needStart = false; loading = true; token += 1 }
            if case .failed = st { needStart = false }
        }
    }

    private func needEngineStart() -> Bool {
        guard m.currentHost == "127.0.0.1" || m.currentHost == "localhost" else { return false }
        switch m.engine {
        case .ready: return false
        default: return true
        }
    }

    private var bar: some View {
        HStack(spacing: 6) {
            Button { dismiss() } label: { Image(systemName: "xmark").font(.system(size: 13, weight: .semibold)) }
                .buttonStyle(TopBtn())
            Button { path = "/"; loading = true; failed = false; token += 1 } label: {
                Text("自选清单").font(.system(size: 11, weight: path == "/" ? .bold : .regular))
            }.buttonStyle(TopBtn())
            Button { path = "/backtest"; loading = true; failed = false; token += 1 } label: {
                Text("回测报告").font(.system(size: 11, weight: path == "/backtest" ? .bold : .regular))
            }.buttonStyle(TopBtn())
            Spacer(minLength: 2)
            Text(base.replacingOccurrences(of: "http://", with: ""))
                .font(.system(size: 9)).foregroundStyle(Pal.sub2).lineLimit(1)
            Button { loading = true; failed = false; token += 1 } label: {
                Image(systemName: "arrow.clockwise").font(.system(size: 13, weight: .semibold))
            }.buttonStyle(TopBtn())
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 6)
        .background(Color(hex: 0x111614))
        .overlay(Rectangle().fill(Pal.line).frame(height: 0.5), alignment: .bottom)
    }
}
