import SwiftUI

struct HomeView: View {
    @EnvironmentObject var m: AppModel

    @State private var secs: [SecBox] = []
    @State private var size: CGSize = .zero
    @State private var zoom: CGFloat = 1
    @State private var pan: CGSize = .zero
    @State private var activeCode: String? = nil
    @State private var tip: TileBox? = nil
    @State private var tipPos: CGPoint = .zero
    @State private var dragMode: DragMode = .none
    @State private var dragStartZoom: CGFloat = 1
    @State private var dragStartPan: CGSize = .zero
    @State private var drawerOpen = false
    @State private var infoKind: InfoKind? = nil
    @State private var settingsOpen = false
    @State private var webOpen = false
    @State private var detailCode: String? = nil
    @State private var lastTapAt: Date? = nil
    @State private var lastTapLoc: CGPoint? = nil

    enum DragMode { case none, pan, pinch }
    enum InfoKind: String, Identifiable { case help, market
        var id: String { rawValue }
    }

    private let padX: CGFloat = 8

    var body: some View {
        ZStack {
            Pal.bg.ignoresSafeArea()
            VStack(spacing: 0) {
                topBar
                ScrollView(.vertical, showsIndicators: false) {
                    VStack(alignment: .leading, spacing: 6) {
                        titleRow
                        indexBar
                        legendRow
                    }
                    .padding(.horizontal, padX)
                    .padding(.top, 2)
                }
                .frame(maxHeight: 112)
                treeArea
                footer
            }

            // 悬停信息卡（触摸时贴指针）
            if let t = tip {
                tileTip(t)
                    .position(clampTip(tipPos))
                    .transition(.opacity)
                    .allowsHitTesting(false)
                    .zIndex(20)
            }
        }
        .onAppear { Task { await m.startup() } }
        .onChange(of: m.rows) { _ in rebuild() }
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.didBecomeActiveNotification)) { _ in
            // 回到前台自动刷新一次（有服务时）
            if case .connected = m.conn { Task { await m.loadHeat(force: false) } }
        }
        .sheet(item: $infoKind) { kind in
            InfoSheet(kind: kind).environmentObject(m)
        }
        .sheet(isPresented: $settingsOpen) {
            SettingsSheet().environmentObject(m)
        }
        .fullScreenCover(isPresented: $webOpen) {
            WebViewer().environmentObject(m)
        }
        .sheet(item: Binding(get: { detailCode.map { DetailTarget(code: $0) } },
                             set: { detailCode = $0?.code })) { t in
            QuoteSheet(code: t.code).environmentObject(m)
        }
        .sheet(isPresented: $drawerOpen) {
            WatchListSheet(onPick: { code in
                drawerOpen = false
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { detailCode = code }
            }).environmentObject(m)
        }
    }

    // MARK: - 顶部栏
    private var topBar: some View {
        HStack(spacing: 8) {
            VStack(alignment: .leading, spacing: 1) {
                Text("大模型热力图选股系统")
                    .font(.system(size: 13, weight: .bold))
                    .foregroundStyle(Pal.text)
                Text(connText)
                    .font(.system(size: 10))
                    .foregroundStyle(connColor)
                    .lineLimit(1)
            }
            Spacer(minLength: 4)
            Button { webOpen = true } label: { Text("网页版").font(.system(size: 11, weight: .semibold)) }
                .buttonStyle(TopBtn())
            Button { m.refresh() } label: { Image(systemName: "arrow.clockwise").font(.system(size: 13, weight: .semibold)) }
                .buttonStyle(TopBtn())
            Button { settingsOpen = true } label: { Image(systemName: "gearshape").font(.system(size: 13, weight: .semibold)) }
                .buttonStyle(TopBtn())
            Button { drawerOpen = true } label: { Image(systemName: "list.bullet").font(.system(size: 13, weight: .semibold)) }
                .buttonStyle(TopBtn())
        }
        .padding(.horizontal, padX)
        .padding(.top, 6)
        .padding(.bottom, 4)
    }
    private var connText: String {
        // 默认连本机内嵌引擎：把引擎启动状态显示清楚
        if m.currentHost == "127.0.0.1" || m.currentHost == "localhost" {
            switch m.engine {
            case .starting, .idle:
                return "内嵌行情引擎启动中…"
            case .failed(let why):
                return "内嵌引擎启动失败：\(why)"
            case .ready:
                break
            }
        }
        switch m.conn {
        case .unknown: return "行情服务检测中…"
        case .connected: return (m.currentHost == "127.0.0.1" || m.currentHost == "localhost")
            ? "● 内嵌引擎已就绪 · \(m.sourceLabel)" : "● 行情服务已连接 · \(m.sourceLabel)"
        case .offline(let s): return "○ \(s)"
        }
    }
    private var connColor: Color {
        if m.currentHost == "127.0.0.1" || m.currentHost == "localhost" {
            switch m.engine {
            case .starting, .idle: return Pal.gold2
            case .failed: return Pal.up
            case .ready: break
            }
        }
        switch m.conn {
        case .unknown: return Pal.sub
        case .connected: return Pal.accent
        case .offline: return Pal.sub2
        }
    }

    // MARK: - 标题 + 操作按钮
    private var titleRow: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text("明天会继续吗？")
                .font(.system(size: 26, weight: .heavy, design: .rounded))
                .foregroundStyle(
                    LinearGradient(colors: [Color(hex: 0xFFF1A8), Color(hex: 0xFFE127), Color(hex: 0xF0B429)],
                                   startPoint: .topLeading, endPoint: .bottomTrailing))
                .lineLimit(1)
                .minimumScaleFactor(0.8)
            Spacer(minLength: 2)
            Button { infoKind = .help } label: { Text("说明").font(.system(size: 11)) }
                .buttonStyle(TopBtn())
            Button { infoKind = .market } label: { Text("行情").font(.system(size: 11)) }
                .buttonStyle(TopBtn())
        }
    }

    // MARK: - 指数条 / 涨跌家数
    private var indexBar: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 10) {
                ForEach(m.indexes.filter { ($0.ok ?? true) }) { ix in
                    HStack(spacing: 4) {
                        Text(ix.name).font(.system(size: 11, weight: .semibold)).foregroundStyle(Pal.sub)
                        Text(Fmt.num(ix.price)).font(.system(size: 11, weight: .semibold)).foregroundStyle(Pal.text)
                        Text(Fmt.pct(ix.pct)).font(.system(size: 11, weight: .bold))
                            .foregroundStyle(colorOf(ix.pct))
                    }
                }
                if let up = m.breadth.up, (up > 0 || (m.breadth.down ?? 0) > 0) {
                    HStack(spacing: 3) {
                        Text("涨家").font(.system(size: 11)).foregroundStyle(Pal.sub)
                        Text("\(up)").font(.system(size: 11, weight: .bold)).foregroundStyle(Pal.up)
                        Text("· 跌家").font(.system(size: 11)).foregroundStyle(Pal.sub)
                        Text("\(m.breadth.down ?? 0)").font(.system(size: 11, weight: .bold)).foregroundStyle(Pal.down)
                    }
                }
            }
            .padding(.horizontal, 2)
        }
        .frame(height: 22)
    }
    private func colorOf(_ p: Double?) -> Color {
        guard let p = p else { return Pal.sub }
        return p >= 0 ? Pal.up : Pal.down
    }

    // MARK: - 图例行
    private var legendRow: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                HStack(spacing: 4) {
                    Text("面积").font(.system(size: 10)).foregroundStyle(Pal.sub)
                    Text("总市值").font(.system(size: 10, weight: .bold)).foregroundStyle(Pal.text)
                    Text("√压缩").font(.system(size: 8)).foregroundStyle(Pal.sub2)
                }
                .padding(.horizontal, 6).padding(.vertical, 3)
                .background(RoundedRectangle(cornerRadius: 5).fill(Pal.panel))
                // 渐变条
                HStack(spacing: 3) {
                    Text("-3%").font(.system(size: 9)).foregroundStyle(Pal.down)
                    LinearGradient(colors: [Pal.down, Color(hex: 0x243029), Pal.up],
                                   startPoint: .leading, endPoint: .trailing)
                        .frame(width: 54, height: 6).clipShape(Capsule())
                    Text("+3%").font(.system(size: 9)).foregroundStyle(Pal.up)
                }
                Text("红涨绿跌").font(.system(size: 10)).foregroundStyle(Pal.sub)
            }
            HStack(spacing: 8) {
                Text("自选 \(m.items.count) 只").font(.system(size: 10, weight: .bold)).foregroundStyle(Pal.gold2)
                    .onTapGesture { drawerOpen = true }
                Text("更新 \(m.updatedAt)").font(.system(size: 9)).foregroundStyle(Pal.sub2).lineLimit(1)
                Spacer(minLength: 2)
                Text("双指缩放 · 双击进入行情").font(.system(size: 9)).foregroundStyle(Pal.sub2)
            }
        }
    }

    // MARK: - 树图
    private var treeArea: some View {
        GeometryReader { geo in
            let sizeNow = geo.size
            ZStack {
                if m.rows.isEmpty {
                    VStack(spacing: 8) {
                        ProgressView().tint(Pal.gold)
                        Text(m.loaded ? "暂无自选数据" : "正在加载行情…").font(.system(size: 12)).foregroundStyle(Pal.sub)
                    }.frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    Canvas { ctx, sz in
                        for s in secs {
                            // 板块底板
                            let sp = CGRect(x: s.x, y: s.y, width: s.w, height: s.h)
                            ctx.fill(Path(roundedRect: sp, cornerRadius: 4), with: .color(Color(hex: 0x111614)))
                            if s.showHead {
                                let hp = CGRect(x: s.x + 4, y: s.y + 3, width: s.w - 8, height: 13)
                                let cap = Fmt.big(s.capSum)
                                let pc = Fmt.pct(s.wPct)
                                var txt = AttributedString("\(s.name)  \(cap)  \(pc)")
                                txt.font = .system(size: 10, weight: .bold)
                                txt.foregroundColor = Pal.sub
                                ctx.draw(Text(txt), in: hp)
                            }
                            for t in s.tiles {
                                let r = CGRect(x: t.x, y: t.y, width: t.w, height: t.h)
                                let path = Path(roundedRect: r, cornerRadius: 3)
                                ctx.fill(path, with: .color(t.color))
                                if activeCode == t.code {
                                    ctx.stroke(path, with: .color(Color.white.opacity(0.85)), lineWidth: 1.5)
                                }
                                // 名称 + 涨幅
                                let inner = r.insetBy(dx: 4, dy: 3)
                                guard inner.width > 8, inner.height > 8 else { continue }
                                var nm = AttributedString(t.name)
                                nm.font = .system(size: t.fontSize, weight: .semibold)
                                nm.foregroundColor = Color.white.opacity(0.96)
                                let nmBox = CGRect(x: inner.minX, y: inner.minY, width: inner.width,
                                                   height: min(inner.height, t.fontSize * 1.25))
                                ctx.draw(Text(nm), in: nmBox)
                                if t.showPct, inner.height > t.fontSize * 2.0 {
                                    var pc = AttributedString(Fmt.pct(t.pct))
                                    pc.font = .system(size: max(8, t.fontSize * 0.86), weight: .bold)
                                    pc.foregroundColor = Color.white.opacity(0.92)
                                    let pcBox = CGRect(x: inner.minX, y: nmBox.maxY + 1, width: inner.width,
                                                       height: t.fontSize * 1.2)
                                    ctx.draw(Text(pc), in: pcBox)
                                }
                            }
                        }
                    }
                    .frame(width: sizeNow.width, height: sizeNow.height)
                    .scaleEffect(zoom, anchor: .topLeading)
                    .offset(pan)
                    .contentShape(Rectangle())
                    .gesture(dragGesture)
                    .simultaneousGesture(pinchGesture)
                    .simultaneousGesture(
                        SpatialTapGesture(coordinateSpace: .local)
                            .onEnded { v in
                                let lp = CGPoint(x: (v.location.x - pan.width) / zoom,
                                                 y: (v.location.y - pan.height) / zoom)
                                let now = Date()
                                // 双击：命中格子进入行情
                                if let last = lastTapAt, let lastLoc = lastTapLoc,
                                   now.timeIntervalSince(last) < 0.35,
                                   hypot(lastLoc.x - v.location.x, lastLoc.y - v.location.y) < 30 {
                                    lastTapAt = nil
                                    if let hit = Layout.hit(secs, lp), hit.0.code.count == 6 {
                                        detailCode = hit.0.code
                                        tip = nil; activeCode = nil
                                    }
                                    return
                                }
                                lastTapAt = now; lastTapLoc = v.location
                                // 单击：显示信息卡
                                if let hit = Layout.hit(secs, lp) {
                                    activeCode = hit.0.code
                                    tip = hit.0
                                    tipPos = v.location
                                } else {
                                    activeCode = nil; tip = nil
                                }
                            }
                    )
                }
            }
            .frame(width: sizeNow.width, height: sizeNow.height)
            .onAppear { size = sizeNow; rebuild() }
            .onChange(of: sizeNow) { n in size = n; rebuild() }
            .background(Rectangle().fill(Color.clear).contentShape(Rectangle()))
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .clipped()
        .padding(.horizontal, padX)
        .padding(.top, 4)
        .padding(.bottom, 2)
    }

    private func rebuild() {
        guard size.width > 10, size.height > 10 else { return }
        secs = Layout.compute(m.rows, w: size.width, h: size.height)
    }

    // MARK: - 手势
    private var dragGesture: some Gesture {
        DragGesture(minimumDistance: 2, coordinateSpace: .local)
            .onChanged { v in
                if dragMode == .none {
                    dragMode = .pan
                    dragStartPan = pan
                    tip = nil; activeCode = nil
                }
                if dragMode == .pan {
                    pan = CGSize(width: dragStartPan.width + v.translation.width,
                                 height: dragStartPan.height + v.translation.height)
                    clampPan()
                }
            }
            .onEnded { _ in dragMode = .none }
    }
    private var pinchGesture: some Gesture {
        MagnificationGesture()
            .onChanged { val in
                if dragMode != .pinch {
                    dragMode = .pinch
                    dragStartZoom = zoom
                    tip = nil
                }
                zoom = min(max(dragStartZoom * val, 1), 12)
                if zoom <= 1.001 { pan = .zero }
                clampPan()
            }
            .onEnded { _ in dragMode = .none }
    }
    private func clampPan() {
        let maxX = max(0, (zoom - 1) * size.width)
        let maxY = max(0, (zoom - 1) * size.height)
        pan.width = min(max(pan.width, -maxX), 0)
        pan.height = min(max(pan.height, -maxY), 0)
    }

    // MARK: - 信息卡
    private func tileTip(_ t: TileBox) -> some View {
        let hitRow = m.rows.first { $0.code == t.code }
        return VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 4) {
                Text(t.name).font(.system(size: 12, weight: .bold)).foregroundStyle(Pal.text)
                Text(t.code).font(.system(size: 9)).foregroundStyle(Pal.sub2)
            }
            if let r = hitRow {
                tipRow("现价", Fmt.num(r.price, 3), colorOf(r.pct))
                tipRow("昨收", Fmt.num(r.pre, 3), Pal.sub)
                tipRow("市值", Fmt.big(r.mktcap), Pal.text)
                tipRow("当前涨幅", Fmt.pct(r.pct), colorOf(r.pct))
                tipRow("3日涨幅", Fmt.pct(r.pct3), colorOf(r.pct3))
                tipRow("量比", Fmt.num(r.volRatio), Pal.text)
                tipRow("成交额", Fmt.amountText(r.amount), Pal.text)
                Text(r.industry.isEmpty ? "双击查看行情" : "\(r.industry) · 双击查看行情")
                    .font(.system(size: 9)).foregroundStyle(Pal.sub2).padding(.top, 2)
            }
        }
        .padding(8)
        .frame(width: 152, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color(hex: 0x1D2320)))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color.white.opacity(0.12), lineWidth: 0.5))
        .shadow(color: .black.opacity(0.5), radius: 8, y: 3)
    }
    private func tipRow(_ k: String, _ v: String, _ c: Color) -> some View {
        HStack {
            Text(k).font(.system(size: 10)).foregroundStyle(Pal.sub)
            Spacer(minLength: 6)
            Text(v).font(.system(size: 10, weight: .semibold)).foregroundStyle(c)
        }
    }
    private func clampTip(_ p: CGPoint) -> CGPoint {
        let halfW: CGFloat = 78, halfH: CGFloat = 80
        let x = min(max(p.x, halfW + 4), UIScreen.main.bounds.width - halfW - 4)
        let y = min(max(p.y - halfH - 6, halfH + 8), UIScreen.main.bounds.height - halfH - 8)
        return CGPoint(x: x, y: y)
    }

    // MARK: - 底部
    private var footer: some View {
        HStack(spacing: 8) {
            Text("共 \(m.items.count) 只").font(.system(size: 9)).foregroundStyle(Pal.sub2)
            if case .offline = m.conn {
                Text("离线：仅显示清单").font(.system(size: 9)).foregroundStyle(Pal.sub2)
            }
            Spacer(minLength: 2)
            Text("数据源 \(m.sourceLabel)").font(.system(size: 9)).foregroundStyle(Pal.sub2).lineLimit(1)
        }
        .padding(.horizontal, padX + 2)
        .padding(.top, 2)
        .padding(.bottom, 4)
    }
}

// MARK: - 顶部小按钮样式
struct TopBtn: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .foregroundStyle(Pal.text)
            .padding(.horizontal, 8).padding(.vertical, 5)
            .background(RoundedRectangle(cornerRadius: 6).fill(Pal.panel))
            .overlay(RoundedRectangle(cornerRadius: 6).stroke(Pal.line, lineWidth: 0.5))
            .opacity(configuration.isPressed ? 0.6 : 1)
    }
}

struct DetailTarget: Identifiable {
    let code: String
    var id: String { code }
}
