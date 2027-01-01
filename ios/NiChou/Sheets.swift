import SwiftUI

// MARK: - 自选清单（抽屉）
struct WatchListSheet: View {
    @EnvironmentObject var m: AppModel
    @Environment(\.dismiss) private var dismiss
    var onPick: (String) -> Void

    @State private var q = ""
    @State private var type = "全部"
    @State private var ex = "全部"
    @State private var onlyTradable = false

    private var types: [String] {
        ["全部"] + Array(Set(m.items.map { $0.type })).sorted()
    }
    private var exchanges: [String] {
        ["全部"] + Array(Set(m.items.map { $0.market })).sorted()
    }
    private var filtered: [WatchItem] {
        var out = m.items
        if type != "全部" { out = out.filter { $0.type == type } }
        if ex != "全部" { out = out.filter { $0.market == ex } }
        if onlyTradable { out = out.filter { $0.tradable } }
        let kw = q.trimmingCharacters(in: .whitespaces)
        if !kw.isEmpty {
            out = out.filter { $0.name.localizedCaseInsensitiveContains(kw) || $0.code.contains(kw) || $0.industry.contains(kw) }
        }
        return out
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                VStack(spacing: 6) {
                    HStack {
                        Image(systemName: "magnifyingglass").foregroundStyle(Pal.sub)
                        TextField("搜索名称 / 代码 / 行业", text: $q)
                            .textInputAutocapitalization(.never)
                            .foregroundStyle(Pal.text)
                            .tint(Pal.gold)
                        if !q.isEmpty { Button { q = "" } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(Pal.sub2) } }
                    }
                    .padding(.horizontal, 10).padding(.vertical, 8)
                    .background(RoundedRectangle(cornerRadius: 8).fill(Pal.panel))

                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 6) {
                            chip("全部")
                            ForEach(types.filter { $0 != "全部" }, id: \.self) { t in chip(t) }
                        }
                    }
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 6) {
                            ForEach(exchanges, id: \.self) { e in chip2(e) }
                            Toggle("仅可交易", isOn: $onlyTradable)
                                .toggleStyle(.button)
                                .tint(Pal.accent)
                                .font(.system(size: 11))
                        }
                    }
                }
                .padding(.horizontal, 12).padding(.bottom, 6)

                Text("显示 \(filtered.count) / \(m.items.count) 条")
                    .font(.system(size: 10)).foregroundStyle(Pal.sub2)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 14).padding(.bottom, 4)

                ScrollView {
                    LazyVStack(spacing: 0) {
                        ForEach(filtered) { it in
                            Button { onPick(it.code) } label: {
                                HStack(spacing: 8) {
                                    VStack(alignment: .leading, spacing: 1) {
                                        Text(it.name).font(.system(size: 13, weight: .semibold)).foregroundStyle(Pal.text)
                                        Text("\(it.code) · \(it.type)\(it.tradable ? "" : " · 不可交易")")
                                            .font(.system(size: 10)).foregroundStyle(Pal.sub2)
                                    }
                                    Spacer()
                                    Text(it.industry).font(.system(size: 10)).foregroundStyle(Pal.sub)
                                }
                                .padding(.horizontal, 14).padding(.vertical, 9)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            Divider().overlay(Pal.line)
                        }
                    }
                }
            }
            .background(Pal.bg.ignoresSafeArea())
            .navigationTitle("自选清单")
            .navigationBarTitleDisplayMode(.inline)
            .toolbarBackground(Pal.panel, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
            .toolbarColorScheme(.dark, for: .navigationBar)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("关闭") { dismiss() }.foregroundStyle(Pal.gold2)
                }
            }
        }
        .preferredColorScheme(.dark)
    }

    private func chip(_ t: String) -> some View {
        Button { type = t } label: {
            HStack(spacing: 3) {
                Text(t).font(.system(size: 11, weight: .semibold))
                let n = t == "全部" ? m.items.count : m.items.filter { $0.type == t }.count
                Text("\(n)").font(.system(size: 9)).opacity(0.7)
            }
            .foregroundStyle(type == t ? Pal.bg : Pal.text)
            .padding(.horizontal, 9).padding(.vertical, 5)
            .background(RoundedRectangle(cornerRadius: 7).fill(type == t ? Pal.gold : Pal.panel))
        }
        .buttonStyle(.plain)
    }
    private func chip2(_ e: String) -> some View {
        Button { ex = e } label: {
            Text(e).font(.system(size: 11, weight: .semibold))
                .foregroundStyle(ex == e ? Pal.bg : Pal.sub)
                .padding(.horizontal, 9).padding(.vertical, 5)
                .background(RoundedRectangle(cornerRadius: 7).fill(ex == e ? Pal.gold2 : Pal.panel))
        }
        .buttonStyle(.plain)
    }
}

// MARK: - 行情详情（K 线 + 实时行情）
struct QuoteSheet: View {
    @EnvironmentObject var m: AppModel
    @Environment(\.dismiss) private var dismiss
    let code: String

    @State private var quote: Quote?
    @State private var quoteErr: String?
    @State private var bars: [KBar] = []
    @State private var kErr: String?
    @State private var loading = true

    private var item: WatchItem? { m.items.first { $0.code == code } }
    private var title: String { quote?.name ?? item?.name ?? code }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    if loading {
                        HStack(spacing: 8) { ProgressView().tint(Pal.gold); Text("正在获取行情…").font(.system(size: 12)).foregroundStyle(Pal.sub) }
                    }
                    if let q = quote, q.ok {
                        header(q)
                        kpiGrid(q)
                    } else if let e = quoteErr {
                        errBox(e)
                    }
                    if !bars.isEmpty {
                        klinePanel
                    } else if let e = kErr {
                        errBox(e)
                    }
                }
                .padding(12)
            }
            .background(Pal.bg.ignoresSafeArea())
            .navigationTitle("\(title) \(code)")
            .navigationBarTitleDisplayMode(.inline)
            .toolbarBackground(Pal.panel, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
            .toolbarColorScheme(.dark, for: .navigationBar)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("关闭") { dismiss() }.foregroundStyle(Pal.gold2)
                }
            }
            .task { await load() }
        }
        .preferredColorScheme(.dark)
    }

    private func load() async {
        loading = true
        quoteErr = nil; kErr = nil
        guard case .connected(let b) = m.conn else {
            quoteErr = "未连接行情服务（离线仅显示清单）"
            loading = false
            return
        }
        let type = item?.type ?? ""
        async let qw: QuoteWrap? = try? await ApiClient.shared.get(b, "/api/quote?code=\(code)&type=\(type.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? "")", timeout: 25, as: QuoteWrap.self)
        async let kr: KLineResp? = try? await ApiClient.shared.get(b, "/api/kline?code=\(code)&type=\(type.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? "")", timeout: 25, as: KLineResp.self)
        let (wrapper, k) = await (qw, kr)
        if let w = wrapper {
            if w.ok, var q = w.quote {
                q.ok = true
                if q.name == nil { q.name = item?.name }
                quote = q
            } else {
                quoteErr = w.error ?? "行情获取失败"
            }
        } else { quoteErr = "行情获取失败" }
        if let k = k, k.ok, let raw = k.bars {
            bars = raw.compactMap { row -> KBar? in
                // [date, open, high, low, close, vol, amount]
                guard let d = row.first?.s ?? row.first.flatMap({ $0.v.map { String(format: "%.0f", $0) } }), row.count >= 5 else { return nil }
                return KBar(date: d, open: row[1].double(), high: row[2].double(), low: row[3].double(),
                            close: row[4].double(), volume: row.count > 5 ? row[5].double() : 0,
                            amount: row.count > 6 ? row[6].double() : 0)
            }
        } else if let k = k, !k.ok {
            kErr = k.error ?? "日K获取失败"
        }
        loading = false
    }

    private func header(_ q: Quote) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(Fmt.num(q.price, 3)).font(.system(size: 30, weight: .heavy, design: .rounded)).foregroundStyle(colorOf(q.pct))
                VStack(alignment: .leading, spacing: 1) {
                    Text(Fmt.pct(q.pct)).font(.system(size: 13, weight: .bold)).foregroundStyle(colorOf(q.pct))
                    Text(q.chg.map { String(format: "%+.3f", $0) } ?? "—").font(.system(size: 11)).foregroundStyle(colorOf(q.pct))
                }
                Spacer()
            }
            HStack(spacing: 12) {
                Text("今开 \(Fmt.num(q.open, 3))").font(.system(size: 11)).foregroundStyle(Pal.sub)
                Text("最高 \(Fmt.num(q.high, 3))").font(.system(size: 11)).foregroundStyle(Pal.sub)
                Text("最低 \(Fmt.num(q.low, 3))").font(.system(size: 11)).foregroundStyle(Pal.sub)
                Text("昨收 \(Fmt.num(q.pre, 3))").font(.system(size: 11)).foregroundStyle(Pal.sub)
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Pal.panel))
    }

    private func kpiGrid(_ q: Quote) -> some View {
        let cells: [(String, String)] = [
            ("成交额", Fmt.amountText(q.amount)),
            ("成交量", Fmt.big(q.volume)),
            ("换手率", q.turnover.map { String(format: "%.2f%%", $0) } ?? "—"),
            ("量比", Fmt.num(q.volRatio)),
            ("总市值", Fmt.big(q.mktcap)),
            ("流通市值", Fmt.big(q.floatCap)),
        ]
        return LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible()), GridItem(.flexible())], spacing: 8) {
            ForEach(cells, id: \.0) { c in
                VStack(alignment: .leading, spacing: 2) {
                    Text(c.0).font(.system(size: 9)).foregroundStyle(Pal.sub2)
                    Text(c.1).font(.system(size: 12, weight: .semibold)).foregroundStyle(Pal.text)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(8)
                .background(RoundedRectangle(cornerRadius: 8).fill(Pal.panel))
            }
        }
    }

    private var klinePanel: some View {
        let show = Array(bars.suffix(90))
        let hi = show.map { $0.high }.max() ?? 1
        let lo = show.map { $0.low }.min() ?? 0
        let rng = max(hi - lo, 0.0001)
        return VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("日K（最近\(show.count)根）").font(.system(size: 11, weight: .bold)).foregroundStyle(Pal.text)
                Spacer()
                Text("高 \(Fmt.num(hi, 3))  低 \(Fmt.num(lo, 3))").font(.system(size: 10)).foregroundStyle(Pal.sub)
            }
            Canvas { ctx, sz in
                let w = sz.width, h = sz.height
                let n = max(show.count, 1)
                let step = w / CGFloat(n)
                let bw = max(1.5, step * 0.62)
                // 网格
                for i in 0...4 {
                    let y = h * CGFloat(i) / 4
                    ctx.stroke(Path { p in p.move(to: CGPoint(x: 0, y: y)); p.addLine(to: CGPoint(x: w, y: y)) },
                               with: .color(Pal.line), lineWidth: 0.5)
                }
                for (i, b) in show.enumerated() {
                    let x = (CGFloat(i) + 0.5) * step
                    let yH = h * CGFloat((hi - b.high) / rng)
                    let yL = h * CGFloat((hi - b.low) / rng)
                    let yO = h * CGFloat((hi - b.open) / rng)
                    let yC = h * CGFloat((hi - b.close) / rng)
                    let up = b.close >= b.open
                    let c = up ? Pal.up : Pal.down
                    ctx.stroke(Path { p in p.move(to: CGPoint(x: x, y: yH)); p.addLine(to: CGPoint(x: x, y: yL)) },
                               with: .color(c), lineWidth: 0.8)
                    let top = min(yO, yC), bot = max(yO, yC)
                    let rect = CGRect(x: x - bw / 2, y: top, width: bw, height: max(bot - top, 1))
                    ctx.fill(Path(rect), with: .color(c))
                }
            }
            .frame(height: 190)
            HStack {
                Text(show.first?.date ?? "").font(.system(size: 9)).foregroundStyle(Pal.sub2)
                Spacer()
                Text(show.last?.date ?? "").font(.system(size: 9)).foregroundStyle(Pal.sub2)
            }
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 10).fill(Pal.panel))
    }

    private func errBox(_ msg: String) -> some View {
        Text(msg).font(.system(size: 12)).foregroundStyle(Pal.gold2)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(10)
            .background(RoundedRectangle(cornerRadius: 8).fill(Pal.panel))
    }
    private func colorOf(_ p: Double?) -> Color {
        guard let p = p else { return Pal.text }
        if p > 0 { return Pal.up }
        if p < 0 { return Pal.down }
        return Pal.text
    }
}

// MARK: - 说明 / 行情统计
struct InfoSheet: View {
    @EnvironmentObject var m: AppModel
    @Environment(\.dismiss) private var dismiss
    let kind: HomeView.InfoKind

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    if kind == .help { helpBody } else { marketBody }
                }
                .padding(14)
            }
            .background(Pal.bg.ignoresSafeArea())
            .navigationTitle(kind == .help ? "说明" : "行情统计")
            .navigationBarTitleDisplayMode(.inline)
            .toolbarBackground(Pal.panel, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
            .toolbarColorScheme(.dark, for: .navigationBar)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) { Button("关闭") { dismiss() }.foregroundStyle(Pal.gold2) }
            }
        }
        .preferredColorScheme(.dark)
    }

    private var helpBody: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("这份热力图怎么读").font(.system(size: 14, weight: .bold)).foregroundStyle(Pal.gold)
            Text("面积 = 总市值（√压缩）\n指数与板块指数用成交额代替市值。颜色 = 当前涨幅：红涨绿跌，±3% 封顶。无行情数据的品种显示为灰色。")
                .font(.system(size: 12)).foregroundStyle(Pal.text).lineSpacing(4)
            Text("操作").font(.system(size: 13, weight: .bold)).foregroundStyle(Pal.gold).padding(.top, 4)
            Text("单指拖动平移 · 双指捏合缩放 · 双击方格进入行情详情 · 点顶部「清单」打开自选列表。")
                .font(.system(size: 12)).foregroundStyle(Pal.text).lineSpacing(4)
            Text("数据来源").font(.system(size: 13, weight: .bold)).foregroundStyle(Pal.gold).padding(.top, 4)
            Text("数据由 App 内嵌的行情引擎直接联网抓取（腾讯行情 + 同花顺 + 东方财富涨跌家数），不需要电脑开服务；行情弹窗里的实时快照与日K直接来自同花顺。\n快照时间：\(m.updatedAt)\n有行情数据 \(m.rows.filter { $0.pct != nil }.count) / \(m.rows.count) 只")
                .font(.system(size: 12)).foregroundStyle(Pal.text).lineSpacing(4)
        }
    }

    private var marketBody: some View {
        VStack(alignment: .leading, spacing: 8) {
            let rows = m.rows
            let capSum = rows.reduce(0.0) { $0 + ($1.mktcap ?? 0) }
            let amtSum = rows.reduce(0.0) { $0 + ($1.amount ?? 0) }
            let ups = rows.filter { ($0.pct ?? 0) > 0 }.count
            let downs = rows.filter { ($0.pct ?? 0) < 0 }.count
            let flats = rows.filter { $0.pct != nil && abs($0.pct!) < 0.0001 }.count
            Text("自选合计").font(.system(size: 13, weight: .bold)).foregroundStyle(Pal.gold)
            kv("自选合计总市值", Fmt.big(capSum))
            kv("自选合计成交额", Fmt.amountText(amtSum))
            kv("上涨 · 下跌 · 平盘", "\(ups) · \(downs) · \(flats)")
            if let up = m.breadth.up {
                kv("全市场涨跌家数", "涨\(up) · 跌\(m.breadth.down ?? 0) · 平\(m.breadth.flat ?? 0)")
            }
            Text("板块合计（按总市值）").font(.system(size: 13, weight: .bold)).foregroundStyle(Pal.gold).padding(.top, 6)
            let groups = TreeBuild.groups(rows)
            ForEach(groups) { g in
                HStack {
                    Text(g.name).font(.system(size: 12, weight: .semibold)).foregroundStyle(Pal.text)
                    Spacer()
                    Text("\(g.rows.count)只").font(.system(size: 10)).foregroundStyle(Pal.sub2)
                    Text(Fmt.big(g.capSum)).font(.system(size: 11)).foregroundStyle(Pal.sub)
                    Text(Fmt.pct(g.wPct)).font(.system(size: 11, weight: .bold))
                        .foregroundStyle((g.wPct ?? 0) >= 0 ? Pal.up : Pal.down)
                }
                .padding(.vertical, 6)
                Divider().overlay(Pal.line)
            }
        }
    }
    private func kv(_ k: String, _ v: String) -> some View {
        HStack {
            Text(k).font(.system(size: 12)).foregroundStyle(Pal.sub)
            Spacer()
            Text(v).font(.system(size: 12, weight: .semibold)).foregroundStyle(Pal.text)
        }
        .padding(.vertical, 5)
    }
}

// MARK: - 设置（服务器地址 + 连接测试）
struct SettingsSheet: View {
    @EnvironmentObject var m: AppModel
    @Environment(\.dismiss) private var dismiss

    @State private var host = "127.0.0.1"
    @State private var port = "8765"
    @State private var testing = false
    @State private var testMsg: String? = nil
    @State private var testOK: Bool? = nil

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("服务器地址（如 192.168.1.20）", text: $host)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.URL)
                    TextField("端口", text: $port).keyboardType(.numberPad)
                } header: {
                    Text("行情服务地址")
                } footer: {
                    Text("默认 127.0.0.1 · 8765 连 App 内嵌的行情引擎（随 App 自带 Python 服务，不需要电脑开机或开服务器）。只有想改用电脑/局域网上的行情服务时，才把地址改成那台电脑的 IP。")
                }
                Section {
                    HStack {
                        Text("内嵌引擎")
                        Spacer()
                        Text(m.engine.shortText)
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(m.engine.isReady ? Pal.accent : Pal.gold2)
                    }
                    if let e = m.engineError {
                        Text(e).font(.system(size: 11)).foregroundStyle(Pal.up)
                    }
                    if !m.lanURL.isEmpty {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("局域网访问地址（同一 Wi-Fi 下的手机/电脑浏览器打开）")
                                .font(.system(size: 10.5)).foregroundStyle(Pal.sub2)
                            Text(m.lanURL)
                                .font(.system(size: 12, weight: .semibold))
                                .foregroundStyle(Pal.accent)
                                .textSelection(.enabled)
                        }
                    }
                } header: { Text("引擎状态") } footer: {
                    Text("内嵌引擎默认监听 0.0.0.0（局域网可访问）；本机与网页版仍走 127.0.0.1。首次打开时 iOS 会弹「本地网络」权限，需允许。")
                }
                Section {
                    if let rep = CrashLog.lastReport {
                        Text(rep)
                            .font(.system(size: 11))
                            .foregroundStyle(Pal.up)
                            .textSelection(.enabled)
                    } else {
                        Text("上次运行正常退出（无明显异常）")
                            .font(.system(size: 11))
                            .foregroundStyle(Pal.sub2)
                    }
                } header: { Text("上次运行（崩溃诊断）") } footer: {
                    Text("若闪退：重新打开 App 进本页即可看到上次最后到达的阶段；把这段文字截图反馈即可定位。")
                }
                Section {
                    Button {
                        Task { await testConnection() }
                    } label: {
                        HStack {
                            Text(testing ? "检测中…" : "测试连接")
                            Spacer()
                            if let ok = testOK { Image(systemName: ok ? "checkmark.circle.fill" : "xmark.circle.fill").foregroundStyle(ok ? Pal.accent : Pal.up) }
                        }
                    }
                    if let msg = testMsg {
                        Text(msg).font(.system(size: 11)).foregroundStyle(testOK == true ? Pal.accent : Pal.gold2)
                    }
                    Button("保存并重连") {
                        Task {
                            await m.reconnect(to: host, port: port)
                            dismiss()
                        }
                    }.foregroundStyle(Pal.gold2)
                } header: { Text("连接") }
            }
            .scrollContentBackground(.hidden)
            .background(Pal.bg.ignoresSafeArea())
            .navigationTitle("设置")
            .navigationBarTitleDisplayMode(.inline)
            .toolbarBackground(Pal.panel, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
            .toolbarColorScheme(.dark, for: .navigationBar)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) { Button("关闭") { dismiss() }.foregroundStyle(Pal.gold2) }
            }
            .onAppear { host = m.currentHost; port = "\(m.currentPort)" }
        }
        .preferredColorScheme(.dark)
    }

    private func testConnection() async {
        testing = true; testMsg = nil; testOK = nil
        let h = host.trimmingCharacters(in: .whitespaces)
        guard !h.isEmpty, let p = Int(port) else {
            testMsg = "请填写服务器地址与端口"; testOK = false; testing = false; return
        }
        let base = "http://\(h):\(p)"
        do {
            let st: StateResp = try await ApiClient.shared.get(base, "/api/state", timeout: 4, as: StateResp.self)
            if st.ok, let its = st.items {
                testOK = true; testMsg = "已连接，自选 \(its.count) 只"
            } else {
                testOK = false; testMsg = "服务返回异常"
            }
        } catch {
            testOK = false
            testMsg = "连接失败：\((error as? LocalizedError)?.errorDescription ?? "网络不可达")"
        }
        testing = false
    }
}
