import SwiftUI

@main
struct NiChouApp: App {
    @StateObject private var model = AppModel()
    @Environment(\.scenePhase) private var scenePhase

    init() {
        // 上次进程是否异常退出 → 设置页「上次崩溃」可见；同时装好崩溃信号记录
        CrashLog.begin()
        CrashLog.stage("App 启动（进入 SwiftUI）")
    }

    var body: some Scene {
        WindowGroup {
            HomeView()
                .environmentObject(model)
                .preferredColorScheme(.dark)
        }
        .onChange(of: scenePhase) { phase in
            if phase == .background { CrashLog.markBackground() }
            else if phase == .active { CrashLog.markForeground() }
        }
    }
}
