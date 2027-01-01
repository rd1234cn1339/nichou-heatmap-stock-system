import SwiftUI

// MARK: - 树图颜色（红涨绿跌，与网页版 hmColor 完全一致）
enum TreeColor {
    static func color(_ pct: Double?) -> Color {
        guard let pct = pct else { return Pal.nodata }
        let a = abs(pct)
        if a < 0.05 { return Color(hex: 0x243029) }
        let t = sqrt(min(max(a / 3.6, 0), 1))
        if pct > 0 {
            return t < 0.45
                ? lerp(46, 26, 26, 138, 28, 26, t / 0.45)
                : lerp(138, 28, 26, 214, 52, 40, (t - 0.45) / 0.55)
        }
        return t < 0.45
            ? lerp(18, 34, 26, 10, 84, 46, t / 0.45)
            : lerp(10, 84, 46, 12, 150, 78, (t - 0.45) / 0.55)
    }
    private static func lerp(_ r1: Int, _ g1: Int, _ b1: Int,
                             _ r2: Int, _ g2: Int, _ b2: Int, _ t: Double) -> Color {
        let f = min(max(t, 0), 1)
        return Color(.sRGB,
                     red: (Double(r1) + (Double(r2) - Double(r1)) * f) / 255.0,
                     green: (Double(g1) + (Double(g2) - Double(g1)) * f) / 255.0,
                     blue: (Double(b1) + (Double(b2) - Double(b1)) * f) / 255.0,
                     opacity: 1)
    }
}

// MARK: - 正方形树图（squarified，与网页版 hmSquarify 同一算法）
struct TreeItem: Identifiable {
    let key: String
    let value: Double
    var id: String { key }
}

struct TreeRect: Identifiable {
    let key: String
    let x: Double, y: Double, w: Double, h: Double
    var id: String { key }
}

enum TreeMap {
    static func squarify(_ items: [TreeItem], _ x: Double, _ y: Double, _ w: Double, _ h: Double) -> [TreeRect] {
        var out: [TreeRect] = []
        let list = items.filter { $0.value > 0 }.sorted { $0.value > $1.value }
        guard !list.isEmpty, w > 0, h > 0 else { return out }
        let total = list.reduce(0) { $0 + $1.value }
        let scale = (w * h) / total
        let rest: [(key: String, area: Double)] = list.map { ($0.key, $0.value * scale) }
        // 用队列索引推进，等价于网页版的 i 指针 + row 切片
        var px = x, py = y, pw = w, ph = h
        var idx = 0
        while idx < rest.count {
            let side = min(pw, ph)
            var row: [(key: String, area: Double)] = []
            var rowSum = 0.0
            var worst = Double.greatestFiniteMagnitude
            var j = idx
            while j < rest.count {
                let cand = rest[j]
                let newSum = rowSum + cand.area
                let maxA = max(cand.area, row.map { $0.area }.max() ?? 0)
                let minA = min(cand.area, row.map { $0.area }.min() ?? Double.greatestFiniteMagnitude)
                let w1 = (side * side * maxA) / (newSum * newSum)
                let w2 = (newSum * newSum) / (side * side * minA)
                let candWorst = max(w1, w2)
                if !row.isEmpty && candWorst > worst { break }
                worst = candWorst
                row.append(cand)
                rowSum = newSum
                j += 1
            }
            // 把 row 铺在剩余矩形的边上
            if pw >= ph {
                // 竖列贴左侧
                let rowW = rowSum / ph
                var cy = py
                for r in row {
                    let rh = r.area / rowW
                    out.append(TreeRect(key: r.key, x: px, y: cy, w: rowW, h: rh))
                    cy += rh
                }
                px += rowW; pw -= rowW
            } else {
                // 横排贴上侧
                let rowH = rowSum / pw
                var cx = px
                for r in row {
                    let cw = r.area / rowH
                    out.append(TreeRect(key: r.key, x: cx, y: py, w: cw, h: rowH))
                    cx += cw
                }
                py += rowH; ph -= rowH
            }
            idx = j
        }
        return out
    }
}

// MARK: - 分组构建
struct GroupRow: Identifiable {
    let item: HeatItem
    let area: Double      // 已压缩面积权重
    let nodata: Bool
    var id: String { item.code }
}

struct Group: Identifiable {
    let name: String
    var rows: [GroupRow] = []
    var value: Double = 0        // Σ area
    var capSum: Double = 0       // Σ 市值
    var wPct: Double? = nil      // 面积加权涨跌幅
    var id: String { name }
}

enum TreeBuild {
    static func rawArea(_ d: HeatItem) -> Double {
        if d.type == "指数" || d.type == "板块指数" { return (d.amount ?? 0) > 0 ? d.amount! : 0 }
        if let m = d.mktcap, m > 0 { return m }
        if let a = d.amount, a > 0 { return a }
        return 0
    }
    static func areaValue(_ d: HeatItem) -> Double {
        let raw = rawArea(d)
        return raw > 0 ? sqrt(raw) : 0
    }

    static func groups(_ rows: [HeatItem]) -> [Group] {
        let vals = rows.map { areaValue($0) }.filter { $0 > 0 }.sorted()
        let med = vals.isEmpty ? 1.0 : vals[vals.count / 2]
        let eps = med * 0.10
        var map: [String: Group] = [:]
        for d in rows {
            let key = d.industry.isEmpty ? "其他" : d.industry
            var g = map[key] ?? Group(name: key)
            var a = areaValue(d)
            if a <= 0 { a = eps }
            let nodata = !((d.mktcap ?? 0) > 0 || (d.amount ?? 0) > 0)
            g.rows.append(GroupRow(item: d, area: a, nodata: nodata))
            map[key] = g
        }
        var out = Array(map.values)
        for i in out.indices {
            out[i].rows.sort { $0.area > $1.area }
            out[i].value = out[i].rows.reduce(0) { $0 + $1.area }
            out[i].capSum = out[i].rows.reduce(0) { $0 + ($1.item.mktcap ?? 0) }
            var ws = 0.0, wp = 0.0
            for r in out[i].rows {
                if let p = r.item.pct { ws += r.area; wp += r.area * p }
            }
            out[i].wPct = ws > 0 ? wp / ws : nil
        }
        return out.sorted { $0.value > $1.value }
    }
}

// MARK: - 布局结果（SwiftUI Canvas 直接按此绘制）
struct TileBox: Identifiable {
    let code: String
    let name: String
    let pct: Double?
    let color: Color
    let x: CGFloat, y: CGFloat, w: CGFloat, h: CGFloat
    let fontSize: CGFloat
    let showPct: Bool
    var id: String { code }
}

struct SecBox: Identifiable {
    let name: String
    let capSum: Double
    let wPct: Double?
    let x: CGFloat, y: CGFloat, w: CGFloat, h: CGFloat
    let showHead: Bool
    var tiles: [TileBox] = []
    var id: String { name }
}

enum Layout {
    static let pad: CGFloat = 2
    static let head: CGFloat = 16
    static let gap: CGFloat = 1

    static func compute(_ rows: [HeatItem], w: CGFloat, h: CGFloat) -> [SecBox] {
        let W = max(w, 320), H = max(h, 260)
        let gs = TreeBuild.groups(rows)
        guard !gs.isEmpty else { return [] }
        let secRects = TreeMap.squarify(gs.map { TreeItem(key: $0.name, value: $0.value) },
                                        Double(pad), Double(pad),
                                        Double(W - pad * 2), Double(H - pad * 2))
        let byName = Dictionary(uniqueKeysWithValues: gs.map { ($0.name, $0) })
        var out: [SecBox] = []
        for sr in secRects {
            guard let g = byName[sr.key] else { continue }
            let sw = CGFloat(sr.w) - 2, sh = CGFloat(sr.h) - 2
            let showHead = sr.h >= 34
            let headH: CGFloat = showHead ? head : 0
            var sec = SecBox(name: g.name, capSum: g.capSum, wPct: g.wPct,
                             x: CGFloat(sr.x), y: CGFloat(sr.y), w: sw, h: sh, showHead: showHead)
            let bodyW = sw, bodyH = max(0, sh - headH)
            if bodyW > 4 && bodyH > 4 {
                let tiles = TreeMap.squarify(g.rows.map { TreeItem(key: $0.item.code, value: $0.area) },
                                             0, Double(headH), Double(bodyW), Double(bodyH))
                let byCode = Dictionary(uniqueKeysWithValues: g.rows.map { ($0.item.code, $0) })
                for t in tiles {
                    guard let r = byCode[t.key] else { continue }
                    let tw = max(0, CGFloat(t.w) - gap), th = max(0, CGFloat(t.h) - gap)
                    let cls = fontClass(tw, th)
                    let nm = r.item.name.isEmpty ? r.item.code : r.item.name
                    sec.tiles.append(TileBox(
                        code: r.item.code, name: nm, pct: r.item.pct,
                        color: r.nodata ? Pal.nodata : TreeColor.color(r.item.pct),
                        x: CGFloat(t.x), y: CGFloat(t.y), w: tw, h: th,
                        fontSize: cls.size,
                        showPct: !(cls.tiny && th < 26))
                    )
                }
            }
            out.append(sec)
        }
        return out
    }

    private struct FontClass { let size: CGFloat; let tiny: Bool }
    private static func fontClass(_ w: CGFloat, _ h: CGFloat) -> FontClass {
        let m = min(w, h)
        if m >= 74 && w >= 110 { return FontClass(size: min(h * 0.14, 19), tiny: false) }
        if m >= 46 && w >= 70 { return FontClass(size: min(h * 0.16, 14), tiny: false) }
        if m >= 30 { return FontClass(size: 12, tiny: false) }
        if w < 46 || h < 30 { return FontClass(size: 9, tiny: true) }
        return FontClass(size: 11, tiny: false)
    }

    static func hit(_ secs: [SecBox], _ pt: CGPoint) -> (TileBox, SecBox)? {
        for s in secs.reversed() where pt.x >= s.x && pt.x <= s.x + s.w && pt.y >= s.y && pt.y <= s.y + s.h {
            let headH: CGFloat = s.showHead ? head : 0
            for t in s.tiles.reversed() where pt.x >= t.x && pt.x <= t.x + t.w && pt.y >= t.y && pt.y <= t.y + t.h {
                _ = headH
                return (t, s)
            }
        }
        return nil
    }
}
