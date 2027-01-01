import SwiftUI

// MARK: - 全局状态
@MainActor
final class AppModel: ObservableObject {
    @Published var conn: ConnState = .unknown
    @Published var items: [WatchItem] = []
    // 热力图数据
    @Published var rows: [HeatItem] = []
    @Published var indexes: [IndexRow] = []
    @Published var breadth: Breadth = Breadth()
    @Published var updatedAt: String = "—"
    @Published var sourceLabel: String = "—"
    @Published var loaded = false
    @Published var loading = false
    @Published var lastError: String?

    // 内嵌行情引擎（App 自带 Python 服务，监听 0.0.0.0:8765，不再需要电脑开服务；
    // 0.0.0.0 表示本机 127.0.0.1 与同一 Wi-Fi 下的其它设备都能访问）
    @Published var engine: EngineState = .idle
    /// 最近一次内嵌引擎启动错误（展示在顶部状态条，便于排查）
    @Published var engineError: String?
    /// 内嵌引擎对外局域网地址（如 http://192.168.1.20:8765/），引擎就绪后从 /api/settings 读取，供设置页展示
    @Published var lanURL: String = ""

    // 持久化：服务器地址（默认指向内嵌引擎本机地址）
    @AppStorage("ph") private var savedHost: String = "127.0.0.1"
    @AppStorage("pp") private var savedPort: Double = 8765

    private var engineTask: Task<Void, Never>?

    // 注意：savedPort 是 Double（@AppStorage 不支持 Int），直接字符串插值会变成 "8765.0"
    // 导致 URL 非法（端口不能带小数点）→ URL(string:) 为 nil → ApiError.notConnected。必须转 Int。
    var base: String { "http://\(savedHost):\(Int(savedPort))" }
    var currentHost: String { savedHost }
    var currentPort: Int { Int(savedPort) }

    // 本地自选（离线或服务端无 items 时兜底）
    static let fallbackItems: [WatchItem] = AppModel.loadEmbedded()

    static func loadEmbedded() -> [WatchItem] {
        guard let url = Bundle.main.url(forResource: "watchlist", withExtension: "json"),
              let data = try? Data(contentsOf: url),
              let arr = try? JSONDecoder().decode([WatchItem].self, from: data) else { return [] }
        return arr
    }

    // MARK: - 内嵌引擎生命周期
    /// 后台线程启动内嵌 Python 行情引擎，并轮询其 HTTP 就绪（最多 ~10 秒）。
    func startEmbeddedEngine(maxWait: Double = 10) async {
        if case .ready = engine { return }
        if case .starting = engine, engineTask != nil { return }
        engine = .starting
        engineError = nil
        // 阶段快照：崩溃后下次进设置页能看到卡在哪（signal handler 只写文件，不依赖日志）
        CrashLog.stage("开始启动内嵌引擎（调用 PyRuntimeStart）")
        engineTask = Task.detached(priority: .userInitiated) { [weak self] in
            // PyRuntimeStart 阻塞在 Python 引擎的 serve_forever；CPython 在低内存下初始化失败后允许重试
            for attempt in 1...2 {
                let rc = Int(PyRuntimeStart())
                if rc == 0 { return }
                let err = PyRuntimeLastError() ?? "未知错误"
                await MainActor.run { self?.engineError = "第 \(attempt) 次启动失败：\(err)" }
                if rc == 2 && attempt < 2 {
                    try? await Task.sleep(nanoseconds: 400_000_000)
                    continue
                }
                return
            }
        }
        CrashLog.stage("PyRuntimeStart 已返回，等待引擎 HTTP 就绪")
        let deadline = Date().addingTimeInterval(maxWait)
        while Date() < deadline {
            // 引擎 8765 被占时会顺延到 8766..8774，探测用 PyRuntimeListenPort() 返回的真实端口
            let listenPort = Int(PyRuntimeListenPort())
            let p = listenPort > 0 ? listenPort : (savedPort <= 0 ? 8765 : Int(savedPort))
            if await probeLocalEngine(port: p) {
                if p != Int(savedPort) && p > 0 { savedPort = Double(p) }
                engine = .ready("http://127.0.0.1:\(p)")
                CrashLog.stage("内嵌引擎已就绪，端口 \(p)")
                await loadLanURL(port: p)
                return
            }
            try? await Task.sleep(nanoseconds: 200_000_000)
        }
        engine = .failed(engineError ?? "内嵌引擎启动超时")
        CrashLog.stage("内嵌引擎启动失败：\(engineError ?? "超时")")
    }

    /// 读取内嵌引擎的对外局域网地址（引擎监听 0.0.0.0 时 /api/settings 的 runtime.lan_url）
    private func loadLanURL(port: Int) async {
        guard let url = URL(string: "http://127.0.0.1:\(port)/api/settings") else { return }
        var req = URLRequest(url: url, timeoutInterval: 3)
        req.cachePolicy = .reloadIgnoringLocalCacheData
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let rt = obj["runtime"] as? [String: Any] {
                let lan = (rt["lan_url"] as? String) ?? ""
                let ip = (rt["lan_ip"] as? String) ?? ""
                lanURL = lan.isEmpty && !ip.isEmpty ? "http://\(ip):\(port)/" : lan
            }
        } catch { /* 取不到就不展示，不影响主流程 */ }
    }

    /// 探测本机内嵌引擎（/api/info）
    private func probeLocalEngine(port: Int? = nil) async -> Bool {
        let pp = port ?? Int(savedPort)
        guard let url = URL(string: "http://127.0.0.1:\(pp)/api/info") else { return false }
        var req = URLRequest(url: url, timeoutInterval: 1.5)
        req.cachePolicy = .reloadIgnoringLocalCacheData
        do {
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200 else { return false }
            if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               (obj["engine"] as? String) == "nichou-embedded" {
                return true
            }
            return false
        } catch { return false }
    }

    /// 应用启动：先把内嵌引擎拉起来，再按原有流程连接/加载热力图
    func startup() async {
        // 用户把地址改成了局域网/电脑上的服务时，不启动本机引擎
        if savedHost == "127.0.0.1" || savedHost == "localhost" {
            await startEmbeddedEngine()
        }
        await bootstrap()
    }

    func bootstrap() async {
        conn = .unknown
        // 默认地址先等内嵌引擎就绪（避免冷启动时第一个 /api/state 抢在引擎前面失败）
        if savedHost == "127.0.0.1" || savedHost == "localhost" {
            if case .idle = engine { await startEmbeddedEngine() }
        }
        do {
            let data = try await ApiClient.shared.getData(base, "/api/state", timeout: 2.2)
            let st = try JSONDecoder().decode(StateResp.self, from: data)
            if st.ok, let its = st.items, !its.isEmpty {
                items = its
                conn = .connected(base)
                await loadHeat(force: false)
                return
            }
        } catch { CrashLog.stage("bootstrap /api/state 失败：\(error) base=\(base) engine=\(engine)"); }
        if items.isEmpty { items = Self.fallbackItems }
        if savedHost == "127.0.0.1" || savedHost == "localhost" {
            conn = .offline("内嵌行情引擎未就绪")
        } else {
            conn = .offline("未连接行情服务")
        }
        await loadHeat(force: false)
    }

    func setServer(host: String, port: String) {
        let h = host.trimmingCharacters(in: .whitespaces)
        savedHost = h.isEmpty ? "127.0.0.1" : h
        if let p = Int(port.trimmingCharacters(in: .whitespaces)), (1...65535).contains(p) { savedPort = Double(p) }
    }

    /// 手动切换到某个地址并重连（设置页保存时调用）
    func reconnect(to host: String, port: String) async {
        setServer(host: host, port: port)
        await bootstrap()
    }

    func loadHeat(force: Bool) async {
        if loading { return }
        loading = true
        defer { loading = false }
        guard case .connected(let b) = conn else {
            // 离线：用清单造灰格
            rows = items.map { HeatItem(code: $0.code, name: $0.name, type: $0.type,
                                        industry: $0.industry, tradable: $0.tradable) }
            indexes = []; breadth = Breadth(); updatedAt = "离线：仅显示自选清单"
            sourceLabel = "离线清单"; loaded = true
            return
        }
        do {
            let j = try await ApiClient.shared.get(b, "/api/heatmap" + (force ? "?force=1" : ""),
                                                   timeout: 30, as: HeatResp.self)
            guard j.ok, let its = j.items, !its.isEmpty else { throw ApiError.decode }
            rows = its
            indexes = j.indexes ?? []
            breadth = j.breadth ?? Breadth()
            updatedAt = j.updatedAt ?? "—"
            sourceLabel = (j.source == "qq+ths") ? "腾讯行情 + 同花顺" : (j.source ?? "—")
            lastError = nil
            loaded = true
        } catch {
            // 接口失败：保留已加载数据，首次则灰格
            if rows.isEmpty {
                rows = items.map { HeatItem(code: $0.code, name: $0.name, type: $0.type,
                                            industry: $0.industry, tradable: $0.tradable) }
                sourceLabel = "离线清单"
                updatedAt = "未取到行情快照"
                loaded = true
            }
            lastError = (error as? LocalizedError)?.errorDescription ?? "加载失败"
        }
    }

    func refresh() { Task { await loadHeat(force: true) } }
}

// MARK: - 内嵌引擎状态
enum EngineState: Equatable {
    case idle
    case starting
    case ready(String)   // 本机 base
    case failed(String)

    var shortText: String {
        switch self {
        case .idle: return "未启动"
        case .starting: return "启动中…"
        case .ready: return "运行中"
        case .failed: return "启动失败"
        }
    }
    var isReady: Bool { if case .ready = self { return true }; return false }
}
