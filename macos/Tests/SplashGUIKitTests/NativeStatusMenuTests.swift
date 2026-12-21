import AppKit
import Observation
import Testing
@testable import SplashGUIKit

/// Counts observation-loop firings across the `@Sendable` observation boundary.
private final class ObservationCounter: @unchecked Sendable {
    var value = 0
}

/// The app's wiring, extracted so the test can exercise it: observe the model's menu state
/// outside a view and re-arm on every change (the `withObservationTracking` loop in
/// `AppDelegate.observeMenuState`).
@MainActor
private enum MenuObservationLoop {
    static func start(model: MenuBarViewModel, menu: NativeStatusMenu, counter: ObservationCounter) {
        menu.update(model.menu)
        // The `onChange` closure is `@Sendable`, so the re-arm goes through a box that
        // holds the main-actor work; the box itself is what the closure captures.
        let box = RearmBox {
            counter.value += 1
            menu.update(model.menu)
            arm(model: model, menu: menu, counter: counter)
        }
        withObservationTracking {
            _ = model.menu
        } onChange: {
            Task { @MainActor in box.fire() }
        }
    }

    private static func arm(model: MenuBarViewModel, menu: NativeStatusMenu, counter: ObservationCounter) {
        let box = RearmBox {
            counter.value += 1
            menu.update(model.menu)
            arm(model: model, menu: menu, counter: counter)
        }
        withObservationTracking {
            _ = model.menu
        } onChange: {
            Task { @MainActor in box.fire() }
        }
    }
}

/// Holds the main-actor re-arm work so the `@Sendable` observation closure can capture it.
private final class RearmBox: @unchecked Sendable {
    private let work: @MainActor () -> Void
    init(_ work: @escaping @MainActor () -> Void) { self.work = work }
    @MainActor func fire() { work() }
}

/// The native status menu must reuse its items across updates so a submenu under the mouse
/// is never rebuilt (and closed) while live metrics arrive. These tests pin that mechanism.
@MainActor
@Suite("Native status menu")
struct NativeStatusMenuTests {
    static let model = InstalledModel(id: "mlx-community/Qwen3.8-27B-4bit", format: "mlx",
                                      sizeBytes: 22_870_000_000)

    /// A model row that is mid-download, with a progress percentage.
    static func downloading(_ id: String = "unsloth/Qwen3.8-27B-GGUF:UD-Q4_K_M",
                            progress: Double = 0.4) -> InstalledModel {
        var m = InstalledModel(id: id, format: "gguf", sizeBytes: 17_287_243_366, status: "downloading")
        m.progress = progress
        return m
    }

    func running(_ e: EngineView, models: [InstalledModel]? = [NativeStatusMenuTests.model]) -> MenuInput {
        MenuInput(manager: .running, engine: e, settings: AppSettings(), models: models)
    }

    // MARK: Identity reuse — the fix for the flickering submenu

    @Test func servingStatsItemsSurviveMetricUpdates() {
        let menu = NativeStatusMenu()
        var input = running(engine("busy"))
        input.metrics = LiveMetrics(json: ["engine_state": "busy", "throughput": ["decode_tps": 10.0]])
        menu.update(MenuModel.build(input))
        let statsItem = menu.menu.items.first { $0.title == "Serving Stats" }
        #expect(statsItem?.submenu != nil)
        let before = statsItem!.submenu!.items
        // Item titles are read from attributedTitle, and the items are reused (mutated) in
        // place, so capture the values before updating.
        let beforeTitles = before.map(\.attributedTitle?.string)
        #expect(beforeTitles[0]?.contains("10") == true)

        // A new metrics snapshot arrives: same rows, new numbers.
        input.metrics = LiveMetrics(json: ["engine_state": "busy", "throughput": ["decode_tps": 42.0]])
        menu.update(MenuModel.build(input))
        let after = menu.menu.items.first { $0.title == "Serving Stats" }!.submenu!.items

        #expect(after.map(\.attributedTitle?.string) != beforeTitles,
                "titles should have changed")
        #expect(zip(before, after).allSatisfy { $0 === $1 }, "item identities must survive an update")
        #expect(after[0].attributedTitle?.string.contains("42") == true, "the new tok/s must show up in place")
        #expect(statsItem === menu.menu.items.first { $0.title == "Serving Stats" })
    }

    @Test func switcherModelItemsSurviveStatusChanges() {
        let menu = NativeStatusMenu()
        var input = running(engine("ready"), models: [
            NativeStatusMenuTests.model,
            Self.downloading(),
        ])
        input.settings.showSwitcher = true
        menu.update(MenuModel.build(input))
        let switcher = menu.menu.items.first { $0.title == "Load Model" }!.submenu!
        let modelRows = switcher.items.filter { $0.attributedTitle?.string.contains("/") == true }
        #expect(modelRows.count == 2, "switcher titles: \(switcher.items.map(\.title))")

        // The download finishes: subtitle changes ("Downloading 40 %" -> "Ready"), shape does not.
        var updated = input
        updated.models = [NativeStatusMenuTests.model,
                          InstalledModel(id: "unsloth/Qwen3.8-27B-GGUF:UD-Q4_K_M", format: "gguf",
                                         sizeBytes: 17_287_243_366, status: "ready")]
        menu.update(MenuModel.build(updated))
        let after = switcher.items.filter { $0.attributedTitle?.string.contains("/") == true }
        #expect(zip(modelRows, after).allSatisfy { $0 === $1 }, "model rows must be reused")
        #expect(after[1].attributedTitle?.string.hasPrefix("unsloth/Qwen3.8-27B-GGUF:UD-Q4_K_M") == true)
        #expect(after[1].attributedTitle?.string.contains("GGUF · 16.1 GB") == true,
                "the new subtitle must show up, got \(after[1].attributedTitle?.string ?? "nil")")
    }

    @Test func shapeChangeRebuilds() {
        let menu = NativeStatusMenu()
        menu.update(MenuModel.build(running(engine("ready"))))
        let before = menu.menu.items
        // idle (stopped) has a different number of rows than ready: the menu rebuilds.
        menu.update(MenuModel.build(running(engine("stopped", model: nil))))
        #expect(menu.menu.items.count != before.count)
        #expect(!zip(before, menu.menu.items).allSatisfy { $0 === $1 }, "shape change rebuilds")
    }

    @Test func sameContentUpdateDoesNotRebuild() {
        let menu = NativeStatusMenu()
        menu.update(MenuModel.build(running(engine("ready"))))
        let before = menu.menu.items
        menu.update(MenuModel.build(running(engine("ready"))))
        #expect(zip(before, menu.menu.items).allSatisfy { $0 === $1 })
    }

    // MARK: Item rendering

    @Test func quitHasCommandQAndOptionAlternate() {
        let menu = NativeStatusMenu()
        menu.update(MenuModel.build(running(engine("ready"))))
        // The quit row is the last button; its ⌥ twin is the item right after it.
        let quit = menu.menu.items.first { $0.attributedTitle?.string == "Quit Splashboard" }!
        #expect(quit.title == "Quit Splashboard")
        #expect(quit.keyEquivalent == "q")
        #expect(quit.keyEquivalentModifierMask == .command)
        // The alternate row shares the key and shows only while ⌥ is held.
        let quitIndex = menu.menu.items.firstIndex { $0 === quit }!
        let alt = menu.menu.items[quitIndex + 1]
        // Default settings stop the server on quit, so the ⌥ row keeps it running.
        #expect(alt.title == "Quit and Keep Running")
        #expect(alt.isAlternate)
        #expect(alt.keyEquivalent == "q")
        #expect(alt.keyEquivalentModifierMask == NSEvent.ModifierFlags([.command, .option]))
    }

    @Test func modelRowShowsSubtitleAndCheck() {
        let menu = NativeStatusMenu()
        let models = [NativeStatusMenuTests.model, Self.downloading()]
        var input = running(engine("ready"), models: models)
        input.settings.showSwitcher = true
        menu.update(MenuModel.build(input))
        let switcher = menu.menu.items.first { $0.title == "Load Model" }!.submenu!
        let active = switcher.items[0]
        #expect(active.state == .on, "the loaded model is checked")
        #expect(active.attributedTitle?.string.hasPrefix("mlx-community/Qwen3.8-27B-4bit") == true)
        #expect(active.attributedTitle?.string.contains("MLX · 21.3 GB") == true, "subtitle on line 2")
        let downloading = switcher.items[1]
        #expect(downloading.attributedTitle?.string.contains("Downloading 40 %") == true)
        #expect(downloading.isEnabled == false)
    }

    @Test func textRowsDisabledAndSeparators() {
        let menu = NativeStatusMenu()
        menu.update(MenuModel.build(MenuInput(manager: .down)))
        let header = menu.menu.items[0]
        #expect(header.title == "Splashboard is not running")
        #expect(header.isEnabled == false)
        #expect(header.action == nil)
        #expect(menu.menu.items[1].title == "Start Splashboard")
        #expect(menu.menu.items.contains { $0.isSeparatorItem })
    }

    @Test func helpBecomesToolTip() {
        let menu = NativeStatusMenu()
        menu.update(MenuModel.build(MenuInput(manager: .down)))
        let prefs = menu.menu.items.first { $0.title == "Preferences…" }!
        #expect(prefs.toolTip == "Start Splashboard first")
    }

    // MARK: Commands

    @Test func buttonsDispatchTheirCommand() {
        let menu = NativeStatusMenu()
        var sent: [MenuCommand] = []
        menu.onCommand = { sent.append($0) }
        menu.update(MenuModel.build(running(engine("ready"))))

        func click(_ title: String) {
            let item = menu.menu.items.first { $0.title == title }!
            fire(item)
        }
        click("Quit Splashboard")
        click("Open Admin Panel")
        click("Chat")
        #expect(sent == [.quit(stopServer: true), .openAdmin("/admin/status"), .openAdmin("/admin/chat")])
    }

    @Test func alternateDispatchesItsOwnCommand() {
        let menu = NativeStatusMenu()
        var sent: [MenuCommand] = []
        menu.onCommand = { sent.append($0) }
        menu.update(MenuModel.build(running(engine("ready"))))
        let quit = menu.menu.items.first { $0.attributedTitle?.string == "Quit Splashboard" }!
        let alt = menu.menu.items[menu.menu.items.firstIndex { $0 === quit }! + 1]
        fire(alt)
        #expect(sent == [.quit(stopServer: false)])
    }

    @Test func submenuChildReceivesCommands() {
        let menu = NativeStatusMenu()
        var sent: [MenuCommand] = []
        menu.onCommand = { sent.append($0) }
        var input = running(engine("ready"))
        input.metrics = LiveMetrics(json: ["engine_state": "ready"])
        menu.update(MenuModel.build(input))
        let stats = menu.menu.items.first { $0.title == "Serving Stats" }!.submenu!
        let open = stats.items.last!
        fire(open)
        #expect(sent == [.openAdmin("/admin/status")])
    }

    @Test func disabledButtonsDoNotDispatch() {
        let menu = NativeStatusMenu()
        var sent: [MenuCommand] = []
        menu.onCommand = { sent.append($0) }
        menu.update(MenuModel.build(MenuInput(manager: .down)))
        let prefs = menu.menu.items.first { $0.title == "Preferences…" }!
        #expect(prefs.isEnabled == false)
        // The row keeps its action (that is how it renders), but the renderer refuses
        // to dispatch a command from a disabled item.
        fire(prefs)
        #expect(sent.isEmpty)
    }

    @Test func aReusedRowRunsItsNewCommand() {
        let menu = NativeStatusMenu()
        var sent: [MenuCommand] = []
        menu.onCommand = { sent.append($0) }
        // Starting and crashed have the same shape: a text line, one button, Serving Stats.
        menu.update(MenuModel.build(running(engine("starting"))))
        let slot = menu.menu.items.firstIndex { $0.title == "Cancel Loading" }!
        let item = menu.menu.items[slot]
        menu.update(MenuModel.build(running(engine("crashed"))))
        #expect(menu.menu.items[slot] === item, "the slot is reused")
        #expect(item.title == "Stop Server")
        fire(item)
        #expect(sent == [.stopServer])
    }

    @Test func aReusedQuitRowRunsItsNewCommands() {
        let menu = NativeStatusMenu()
        var sent: [MenuCommand] = []
        menu.onCommand = { sent.append($0) }
        var input = running(engine("ready"))
        menu.update(MenuModel.build(input))
        let quit = menu.menu.items.first { $0.title == "Quit Splashboard" }!
        let alt = menu.menu.items[menu.menu.items.firstIndex { $0 === quit }! + 1]
        input.settings.stopOnQuit = false
        menu.update(MenuModel.build(input))
        #expect(alt.title == "Quit and Stop Server")
        fire(quit)
        fire(alt)
        #expect(sent == [.quit(stopServer: false), .quit(stopServer: true)])
    }

    /// Fires a menu item's action the way AppKit would, without needing a running app.
    private func fire(_ item: NSMenuItem) {
        guard let action = item.action, let target = item.target else { return }
        target.perform(action, with: item)
    }

    // MARK: ViewModel integration

    @Test func metricsUpdatesKeepMenuItemsInPlace() async {
        let (vm, _) = makeViewModel()
        let menu = NativeStatusMenu()
        await vm.refreshEngine()
        vm.applyEngine(engine("ready"))
        menu.update(vm.menu)
        let statsItem = menu.menu.items.first { $0.title == "Serving Stats" }!
        let before = statsItem.submenu!.items

        vm.applyMetrics(LiveMetrics(json: [
            "engine_state": "ready", "throughput": ["decode_tps": 74.2],
            "latency": ["ttft_p50_ms": 310], "memory": ["current_bytes": 24_803_628_236],
        ]))
        menu.update(vm.menu)

        let after = statsItem.submenu!.items
        #expect(zip(before, after).allSatisfy { $0 === $1 }, "a metrics snapshot must not rebuild the menu")
        #expect(after[0].title.contains("74.2"))
        vm.stop()
    }

    /// The same wiring the app uses: observe the model outside a view, re-arm on change, and
    /// push the new state into the menu. The hovered submenu must keep its items.
    @Test func observationLoopDrivesTheMenu() async {
        let (vm, _) = makeViewModel()
        let menu = NativeStatusMenu()
        await vm.refreshEngine()
        vm.applyEngine(engine("ready"))

        let counter = ObservationCounter()
        MenuObservationLoop.start(model: vm, menu: menu, counter: counter)
        let statsItem = menu.menu.items.first { $0.title == "Serving Stats" }!
        let before = statsItem.submenu!.items

        vm.applyMetrics(LiveMetrics(json: ["engine_state": "ready", "throughput": ["decode_tps": 88.8]]))
        // Observation changes are delivered on the next runloop turn.
        try? await Task.sleep(for: .milliseconds(50))

        #expect(counter.value >= 1, "the observation loop must fire")
        let after = statsItem.submenu!.items
        #expect(zip(before, after).allSatisfy { $0 === $1 }, "items survive the observation-driven update")
        #expect(after[0].title.contains("88.8"))
        vm.stop()
    }

    private func makeViewModel() -> (MenuBarViewModel, MockHost) {
        let vm = MenuBarViewModel(api: MockAPI(), settings: AppSettings(),
                                  paths: HomePaths(base: URL(fileURLWithPath: "/tmp/sg")),
                                  notifier: MockNotifier(), gpu: StubGPU(value: nil))
        let host = MockHost()
        vm.host = host
        return (vm, host)
    }
}
