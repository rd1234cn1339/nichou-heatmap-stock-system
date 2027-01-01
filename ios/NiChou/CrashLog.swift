import Foundation
import Darwin

// 信号处理器必须是顶层 C 函数指针（不能捕获上下文）。这里用全局 buffer 存路径。
// 信号处理器里只调用 open/write/close/_exit，不分配内存、不碰 Swift 运行时。
private nonisolated(unsafe) var gCrashPath: [CChar] = []

private func crashSignalHandler(_ sig: Int32) {
    let label: String
    switch sig {
    case SIGSEGV: label = "SIGSEGV(段错误)"
    case SIGABRT: label = "SIGABRT(abort)"
    case SIGBUS: label = "SIGBUS"
    case SIGILL: label = "SIGILL(非法指令)"
    case SIGFPE: label = "SIGFPE(算术异常)"
    case SIGTRAP: label = "SIGTRAP"
    case SIGSYS: label = "SIGSYS"
    default: label = "SIG\(sig)"
    }
    let msg = "信号 \(sig) \(label)\n"
    let bytes = Array(msg.utf8)
    let fd = open(gCrashPath, O_WRONLY | O_CREAT | O_TRUNC, 0o644)
    if fd >= 0 {
        _ = bytes.withUnsafeBytes { write(fd, $0.baseAddress, bytes.count) }
        close(fd)
    }
    _exit(126)
}

/// 记录「上一次进程是怎么结束的」。
///
/// iOS 闪退（SIGSEGV / SIGABRT / SIGTRAP / 被系统杀）时用户不连电脑拿不到 syslog，
/// 所以这里做两件事：
///  1) 进程启动时检查上次是否留有「运行中」标记 —— 有则说明上次不是正常退出（崩溃 / 被杀），
///     把上次记录的阶段快照写到 lastReport；
///  2) 装信号处理器，崩溃信号发生时把信号名 + 阶段快照立刻写到 crash.txt。
/// 下次进 App 时，设置页「上次运行（崩溃诊断）」一栏可直接看到内容。
enum CrashLog {
    private static let dir: URL = {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSTemporaryDirectory())
        let d = base.appendingPathComponent("nichou", isDirectory: true)
        try? FileManager.default.createDirectory(at: d, withIntermediateDirectories: true)
        return d
    }()
    private static var stageFile: URL { dir.appendingPathComponent("stage.txt") }
    private static var runningFile: URL { dir.appendingPathComponent("running.flag") }
    private static var crashFile: URL { dir.appendingPathComponent("crash.txt") }
    private static var backgroundFile: URL { dir.appendingPathComponent("background.flag") }
    private static var pyLogFile: URL { dir.appendingPathComponent("py_runtime.log") }

    /// 上次是否异常退出（崩溃 / 被杀 / 断电）
    private(set) static var lastWasAbnormal = false
    /// 上次异常退出的报告（阶段 + 信号），供设置页展示
    private(set) static var lastReport: String?

    /// 当前最后阶段（用于启动超时文案）
    static func currentStage() -> String {
        ((try? String(contentsOf: stageFile, encoding: .utf8))?
            .trimmingCharacters(in: .whitespacesAndNewlines)) ?? "—"
    }

    /// 记录当前阶段（写入 stage.txt），崩溃后下次能知道走到哪一步
    static func stage(_ s: String) {
        let line = "\(s)\n"
        if let data = line.data(using: .utf8) { try? data.write(to: stageFile, options: .atomic) }
    }

    /// 进入后台标记：iOS 在后台回收进程属正常生命周期，不能误报成崩溃
    static func markBackground() {
        stage("进入后台")
        try? Data("\(Date())\n".utf8).write(to: backgroundFile, options: .atomic)
    }

    /// 回到前台：清除后台标记
    static func markForeground() {
        try? FileManager.default.removeItem(at: backgroundFile)
        stage("回到前台")
    }

    /// 启动时调用：判断上次是否异常退出，准备本次运行标记，安装信号处理器
    static func begin() {
        let fm = FileManager.default
        let hadRunning = fm.fileExists(atPath: runningFile.path)
        let hadBackground = fm.fileExists(atPath: backgroundFile.path)
        let oldStage = (try? String(contentsOf: stageFile, encoding: .utf8))?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let oldCrash = (try? String(contentsOf: crashFile, encoding: .utf8))?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let pyLog = (try? String(contentsOf: pyLogFile, encoding: .utf8))?
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .split(separator: "\n").suffix(3).joined(separator: "\n")
        if hadRunning {
            if hadBackground && (oldCrash == nil || oldCrash!.isEmpty) {
                // iOS 后台回收：不是崩溃，也不代表引擎代码出错
                lastWasAbnormal = false
                var parts: [String] = ["上次进入后台后被系统回收（iOS 正常生命周期，非崩溃）"]
                if let s = oldStage, !s.isEmpty { parts.append("最后阶段：\(s)") }
                lastReport = parts.joined(separator: "\n")
            } else {
                lastWasAbnormal = true
                var parts: [String] = ["上次异常退出（崩溃 / 被系统杀）"]
                if let c = oldCrash, !c.isEmpty { parts.append("崩溃信号：\(c)") }
                if let s = oldStage, !s.isEmpty { parts.append("最后阶段：\(s)") }
                if let p = pyLog, !p.isEmpty { parts.append("Python 日志尾部：\n\(p)") }
                lastReport = parts.joined(separator: "\n")
            }
        }
        try? fm.removeItem(at: crashFile)
        try? fm.removeItem(at: backgroundFile)
        try? Data("\(Date())\n".utf8).write(to: runningFile, options: .atomic)
        stage("App 启动")
        installSignalHandlers()
    }

    /// 正常退出时调用（applicationWillTerminate）
    static func markCleanExit() {
        try? FileManager.default.removeItem(at: runningFile)
        try? FileManager.default.removeItem(at: backgroundFile)
    }

    private static func installSignalHandlers() {
        let path = crashFile.path
        gCrashPath = Array(path.utf8CString)
        let sigs: [Int32] = [SIGSEGV, SIGABRT, SIGBUS, SIGILL, SIGFPE, SIGTRAP, SIGSYS]
        var sa = sigaction()
        sa.__sigaction_u.__sa_handler = crashSignalHandler
        sigemptyset(&sa.sa_mask)
        sa.sa_flags = 0
        for s in sigs { sigaction(s, &sa, nil) }
    }
}
