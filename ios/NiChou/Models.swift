import SwiftUI

// MARK: - 颜色（红涨绿跌，与网页版热力图一致）
extension Color {
    init(hex: UInt32) {
        self.init(.sRGB,
                  red: Double((hex >> 16) & 0xFF) / 255.0,
                  green: Double((hex >> 8) & 0xFF) / 255.0,
                  blue: Double(hex & 0xFF) / 255.0,
                  opacity: 1.0)
    }
}

enum Pal {
    static let bg       = Color(hex: 0x0B0D0C)
    static let panel    = Color(hex: 0x141816)
    static let panel2   = Color(hex: 0x1A201D)
    static let line     = Color(hex: 0x232A27)
    static let text     = Color(hex: 0xECF2EE)
    static let sub      = Color(hex: 0x8A9690)
    static let sub2     = Color(hex: 0x69746F)
    static let gold     = Color(hex: 0xFFE127)
    static let gold2    = Color(hex: 0xF5C542)
    static let up       = Color(hex: 0xD63428)
    static let down     = Color(hex: 0x0C964E)
    static let flat     = Color(hex: 0x243029)
    static let nodata   = Color(hex: 0x2A332F)
    static let accent   = Color(hex: 0x35A06E)
}

// MARK: - 模型
struct WatchItem: Codable, Identifiable, Hashable, Equatable {
    let code: String
    let name: String
    let type: String          // ETF / LOF / 股票 / 指数 / 板块指数
    let market: String
    let industry: String
    let tradable: Bool
    let serial: Int
    var id: String { code }

    enum CodingKeys: String, CodingKey {
        case code = "代码", name = "名称", type = "类型", market = "交易所"
        case industry = "行业", tradable = "可交易", serial = "序号"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        code   = (try? c.decode(String.self, forKey: .code)) ?? ""
        name   = (try? c.decode(String.self, forKey: .name)) ?? code
        type   = (try? c.decode(String.self, forKey: .type)) ?? "股票"
        market = (try? c.decode(String.self, forKey: .market)) ?? ""
        industry = (try? c.decode(String.self, forKey: .industry)) ?? "其他"
        let tr = try? c.decode(String.self, forKey: .tradable)
        tradable = (tr == "是")
        serial = (try? c.decode(Int.self, forKey: .serial)) ?? 0
    }
    init(code: String, name: String, type: String = "股票", market: String = "", industry: String = "其他",
         tradable: Bool = true, serial: Int = 0) {
        self.code = code; self.name = name; self.type = type; self.market = market
        self.industry = industry; self.tradable = tradable; self.serial = serial
    }
}

struct Quote: Codable, Equatable {
    var ok: Bool = false
    var name: String?
    var price: Double?
    var pre: Double?
    var open: Double?
    var high: Double?
    var low: Double?
    var pct: Double?
    var chg: Double?
    var amount: Double?
    var volume: Double?
    var turnover: Double?
    var volRatio: Double?
    var mktcap: Double?
    var floatCap: Double?
    var src: String?
    var error: String?

    enum CodingKeys: String, CodingKey {
        case ok, name, price, pre, open, high, low, pct, chg, amount, turnover, src, error
        case volume = "vol", volRatio = "vol_ratio", mktcap, floatCap = "float_cap"
    }
    init() {}
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        ok = (try? c.decode(Bool.self, forKey: .ok)) ?? true
        name = try? c.decode(String.self, forKey: .name)
        price = Self.flex(c, .price); pre = Self.flex(c, .pre); open = Self.flex(c, .open)
        high = Self.flex(c, .high); low = Self.flex(c, .low); pct = Self.flex(c, .pct)
        chg = Self.flex(c, .chg); amount = Self.flex(c, .amount); volume = Self.flex(c, .volume)
        turnover = Self.flex(c, .turnover); volRatio = Self.flex(c, .volRatio)
        mktcap = Self.flex(c, .mktcap); floatCap = Self.flex(c, .floatCap)
        src = try? c.decode(String.self, forKey: .src)
        error = try? c.decode(String.self, forKey: .error)
    }
    /// 接口里数字可能是 Double / Int / 字符串，统一转 Double
    private static func flex(_ c: KeyedDecodingContainer<CodingKeys>, _ k: CodingKeys) -> Double? {
        if let d = try? c.decode(Double.self, forKey: k) { return d }
        if let i = try? c.decode(Int.self, forKey: k) { return Double(i) }
        if let s = try? c.decode(String.self, forKey: k) { return Double(s) }
        return nil
    }
}

/// /api/quote 外层包装：{"ok":true,"quote":{...},"source":"ths"}
struct QuoteWrap: Codable {
    var ok: Bool = false
    var quote: Quote?
    var source: String?
    var error: String?
}

struct KBar: Identifiable {
    let date: String
    let open: Double, high: Double, low: Double, close: Double
    let volume: Double, amount: Double
    var id: String { date }
}

struct KLineResp: Codable {
    var ok: Bool = false
    var name: String?
    var bars: [[JSONAny]]?
    var src: String?
    var error: String?
}

/// 解析 [String, Double, ...] 这种混合数组
struct JSONAny: Codable {
    let v: Double?
    let s: String?
    init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if let d = try? c.decode(Double.self) { v = d; s = nil; return }
        if let i = try? c.decode(Int.self) { v = Double(i); s = nil; return }
        if let t = try? c.decode(String.self) { s = t; v = Double(t); return }
        v = nil; s = nil
    }
    func double(_ fallback: Double = 0) -> Double { v ?? fallback }
}

struct HeatItem: Codable, Identifiable, Equatable {
    let code: String
    let name: String
    let type: String
    let industry: String
    let tradable: Bool
    let price: Double?
    let pre: Double?
    let pct: Double?
    let chg: Double?
    let amount: Double?
    let volRatio: Double?
    let mktcap: Double?
    let floatCap: Double?
    let pct3: Double?
    let src: String?
    var id: String { code }

    enum CodingKeys: String, CodingKey {
        case code = "代码", name = "名称", type = "类型", industry = "行业", tradable = "可交易"
        case price, pre, pct, chg, amount, pct3, src
        case volRatio = "vol_ratio", mktcap, floatCap = "float_cap"
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        code = (try? c.decode(String.self, forKey: .code)) ?? ""
        name = (try? c.decode(String.self, forKey: .name)) ?? code
        type = (try? c.decode(String.self, forKey: .type)) ?? "股票"
        industry = (try? c.decode(String.self, forKey: .industry)) ?? "其他"
        tradable = ((try? c.decode(String.self, forKey: .tradable)) == "是")
        price = Self.flex(c, .price); pre = Self.flex(c, .pre); pct = Self.flex(c, .pct)
        chg = Self.flex(c, .chg); amount = Self.flex(c, .amount); volRatio = Self.flex(c, .volRatio)
        mktcap = Self.flex(c, .mktcap); floatCap = Self.flex(c, .floatCap); pct3 = Self.flex(c, .pct3)
        src = try? c.decode(String.self, forKey: .src)
    }
    init(code: String, name: String, type: String, industry: String, tradable: Bool) {
        self.code = code; self.name = name; self.type = type; self.industry = industry
        self.tradable = tradable; self.price = nil; self.pre = nil; self.pct = nil
        self.chg = nil; self.amount = nil; self.volRatio = nil; self.mktcap = nil
        self.floatCap = nil; self.pct3 = nil; self.src = nil
    }
    private static func flex(_ c: KeyedDecodingContainer<CodingKeys>, _ k: CodingKeys) -> Double? {
        if let d = try? c.decode(Double.self, forKey: k) { return d }
        if let i = try? c.decode(Int.self, forKey: k) { return Double(i) }
        if let s = try? c.decode(String.self, forKey: k) { return Double(s) }
        return nil
    }
}

struct IndexRow: Codable, Identifiable, Equatable {
    let name: String
    let price: Double?
    let pct: Double?
    let ok: Bool?
    var id: String { name }
    enum CodingKeys: String, CodingKey { case name, price, pct, ok, code }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = (try? c.decode(String.self, forKey: .name)) ?? ""
        price = Self.flex(c, .price)
        pct = Self.flex(c, .pct)
        ok = try? c.decode(Bool.self, forKey: .ok)
    }
    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(name, forKey: .name)
        try c.encodeIfPresent(price, forKey: .price)
        try c.encodeIfPresent(pct, forKey: .pct)
        try c.encodeIfPresent(ok, forKey: .ok)
    }
    private static func flex(_ c: KeyedDecodingContainer<CodingKeys>, _ k: CodingKeys) -> Double? {
        if let d = try? c.decode(Double.self, forKey: k) { return d }
        if let i = try? c.decode(Int.self, forKey: k) { return Double(i) }
        if let s = try? c.decode(String.self, forKey: k) { return Double(s) }
        return nil
    }
}

struct Breadth: Codable, Equatable {
    var up: Int?
    var down: Int?
    var flat: Int?
    var date: String?
}

struct HeatResp: Codable, Equatable {
    var ok: Bool = false
    var ts: Double?
    var updatedAt: String?
    var source: String?
    var sourceNote: String?
    var indexes: [IndexRow]?
    var breadth: Breadth?
    var items: [HeatItem]?
    var missing: [String]?
    var srcCounts: [String: Int]?

    enum CodingKeys: String, CodingKey {
        case ok, ts, source, indexes, breadth, items, missing
        case updatedAt = "updated_at", sourceNote = "source_note", srcCounts = "src_counts"
    }
}

struct ServerCfg: Codable {
    var host: String = "127.0.0.1"
    var port: Int = 8765
    var baseURL: String {
        let h = host.isEmpty ? "127.0.0.1" : host
        return "http://\(h):\(port)"
    }
}
