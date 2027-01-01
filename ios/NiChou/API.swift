import Foundation

// MARK: - 数值格式化（与网页版一致的口径）
enum Fmt {
    static func pct(_ v: Double?) -> String {
        guard let v = v else { return "—" }
        let s = v > 0 ? "+" : ""
        return String(format: "%@%.2f%%", s, v)
    }
    static func num(_ v: Double?, _ digits: Int = 2) -> String {
        guard let v = v else { return "—" }
        return String(format: "%.\(digits)f", v)
    }
    /// 亿 / 万亿
    static func big(_ v: Double?) -> String {
        guard let v = v, v > 0 else { return "—" }
        if v >= 1e12 { return String(format: "%.2f万亿", v / 1e12) }
        if v >= 1e8 { return String(format: "%.2f亿", v / 1e8) }
        if v >= 1e4 { return String(format: "%.1f万", v / 1e4) }
        return String(format: "%.0f", v)
    }
    /// 成交额（元 → 亿）
    static func amountText(_ v: Double?) -> String {
        guard let v = v, v > 0 else { return "—" }
        if v >= 1e8 { return String(format: "%.2f亿", v / 1e8) }
        if v >= 1e4 { return String(format: "%.1f万", v / 1e4) }
        return String(format: "%.0f", v)
    }
}

// MARK: - API 客户端
enum ApiError: LocalizedError {
    case notConnected
    case http(Int)
    case decode
    case timeout
    case underlying(String)

    var errorDescription: String? {
        switch self {
        case .notConnected: return "未连接本地行情服务"
        case .http(let c): return "服务返回错误（\(c)）"
        case .decode: return "行情服务返回格式异常"
        case .timeout: return "请求超时，请重试"
        case .underlying(let m): return m
        }
    }
}

final class ApiClient {
    static let shared = ApiClient()
    private let session: URLSession
    private init() {
        let cfg = URLSessionConfiguration.default
        cfg.timeoutIntervalForRequest = 20
        cfg.requestCachePolicy = .reloadIgnoringLocalCacheData
        cfg.httpAdditionalHeaders = ["Accept": "application/json"]
        session = URLSession(configuration: cfg)
    }

    func get<T: Decodable>(_ base: String, _ path: String, timeout: TimeInterval = 20, as: T.Type) async throws -> T {
        guard !base.isEmpty, let url = URL(string: base + path) else { throw ApiError.notConnected }
        return try await fetch(url, timeout: timeout)
    }

    func getData(_ base: String, _ path: String, timeout: TimeInterval = 20) async throws -> Data {
        guard !base.isEmpty, let url = URL(string: base + path) else { throw ApiError.notConnected }
        return try await fetchData(url, timeout: timeout)
    }

    private func fetchData(_ url: URL, timeout: TimeInterval) async throws -> Data {
        var req = URLRequest(url: url, timeoutInterval: timeout)
        req.httpMethod = "GET"
        do {
            let (data, resp) = try await session.data(for: req)
            guard let http = resp as? HTTPURLResponse else { throw ApiError.decode }
            guard (200...299).contains(http.statusCode) else { throw ApiError.http(http.statusCode) }
            return data
        } catch let e as ApiError {
            throw e
        } catch let e as URLError where e.code == .timedOut {
            throw ApiError.timeout
        } catch {
            throw ApiError.underlying(error.localizedDescription)
        }
    }

    private func fetch<T: Decodable>(_ url: URL, timeout: TimeInterval) async throws -> T {
        let data = try await fetchData(url, timeout: timeout)
        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            throw ApiError.decode
        }
    }
}

// MARK: - 连接状态
enum ConnState: Equatable {
    case unknown
    case connected(String)   // base
    case offline(String)
}

struct StateResp: Codable {
    var ok: Bool = false
    var items: [WatchItem]?
}
