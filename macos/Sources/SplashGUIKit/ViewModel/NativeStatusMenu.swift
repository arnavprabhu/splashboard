import AppKit

/// Two-line label for a model row: the id on top, the format/size below in secondary colour.
@MainActor
private func modelLabel(_ button: MenuItem) -> NSAttributedString {
    let label = NSMutableAttributedString(string: button.title, attributes: [
        .font: NSFont.menuFont(ofSize: 0),
    ])
    if let subtitle = button.subtitle {
        label.append(NSAttributedString(string: "\n" + subtitle, attributes: [
            .font: NSFont.menuFont(ofSize: 0), .foregroundColor: NSColor.secondaryLabelColor,
        ]))
    }
    return label
}

/// What one row of a menu level is: enough to decide whether an update can reuse the item.
private enum RowShape: Equatable {
    case text
    case separator
    case button(shortcut: String?, hasAlternate: Bool)
    case submenu

    init(_ entry: MenuEntry) {
        switch entry {
        case .text: self = .text
        case .separator: self = .separator
        case .button(let b): self = .button(shortcut: b.shortcut.map(String.init), hasAlternate: b.alternate != nil)
        case .submenu: self = .submenu
        }
    }
}

/// Renders `MenuModel`'s entries as one native `NSMenu` and keeps it in place across updates.
///
/// The menu bar app used to render the same entries through SwiftUI's `MenuBarExtra`, which
/// rebuilds its `NSMenu` on every state change. While the menu was open the live metrics stream
/// kept firing, so the submenu under the mouse was rebuilt — and closed — mid-hover. This
/// renderer builds the items once and, on each update, rewrites the items whose slot keeps the
/// same shape instead of replacing them; a submenu the user is hovering over is never rebuilt.
///
/// Only a change of shape — a different number of rows, or a row of a different kind — rebuilds
/// that level. Content changes (a new tok/s, a different TTFT) rewrite titles in place.
@MainActor
public final class NativeStatusMenu: NSObject, NSMenuDelegate {
    /// The menu shown by the status item.
    public let menu = NSMenu()

    /// Runs a menu command; set once by the owner before the first `update`.
    public var onCommand: ((MenuCommand) -> Void)?

    /// One row of the menu: its item and the entries that produced it.
    private struct Row {
        let item: NSMenuItem
        let entry: MenuEntry
        let shape: RowShape
        /// Submenu rows own a child renderer so nested updates reuse their items too.
        var child: NativeStatusMenu?
        /// The ⌥ row of a button row (the quit flip); nil otherwise.
        var alternate: NSMenuItem?
    }

    private var rows: [Row] = []

    public override init() {
        super.init()
        menu.delegate = self
        menu.autoenablesItems = false
    }

    /// Rewrites the menu for `entries`, reusing every item whose slot keeps the same shape.
    public func update(_ entries: [MenuEntry]) {
        if rows.count != entries.count || rows.map(\.shape) != entries.map(RowShape.init) {
            rebuild(entries)
            return
        }
        for (row, entry) in zip(rows, entries) {
            row.item.attributedTitle = Self.attributedTitle(of: entry)
            row.item.isEnabled = Self.isEnabled(of: entry)
            if case .button(let button) = entry {
                row.item.state = button.checked ? NSControl.StateValue.on : .off
                row.item.toolTip = button.help
                // A reused slot can carry a different command (Cancel Loading becomes Stop Server,
                // another model takes a switcher row), so the command is rewritten with the title.
                row.item.representedObject = CommandBox(button.command)
                if let alt = button.alternate, let altItem = row.alternate {
                    altItem.attributedTitle = Self.attributedText(alt.title)
                    altItem.toolTip = nil
                    altItem.representedObject = CommandBox(alt.command)
                }
            } else {
                row.item.state = NSControl.StateValue.off
                row.item.toolTip = nil
            }
            if case .submenu(_, _, let children) = entry, let child = row.child {
                child.update(children)
            }
        }
    }

    // MARK: Building

    private func rebuild(_ entries: [MenuEntry]) {
        menu.removeAllItems()
        rows = entries.map { entry in
            let item = makeItem(for: entry)
            menu.addItem(item)
            var row = Row(item: item, entry: entry, shape: RowShape(entry))
            var alternate: NSMenuItem?
            if case .button(let button) = entry, let alt = button.alternate {
                let altItem = makeAlternate(for: alt, primary: item)
                menu.addItem(altItem)
                alternate = altItem
            }
            if case .submenu(_, _, let children) = entry {
                let child = NativeStatusMenu()
                child.onCommand = onCommand
                child.update(children)
                item.submenu = child.menu
                row.child = child
            }
            row.alternate = alternate
            return row
        }
    }

    // MARK: Item factory

    private func makeItem(for entry: MenuEntry) -> NSMenuItem {
        switch entry {
        case .text(let text):
            let item = NSMenuItem()
            item.attributedTitle = Self.attributedText(text)
            item.isEnabled = false
            return item
        case .separator:
            return .separator()
        case .button(let button):
            let item = makeButton(button.title, button.command, button.shortcut)
            item.attributedTitle = Self.attributedTitle(of: entry)
            item.target = self
            item.isEnabled = button.enabled
            item.state = button.checked ? NSControl.StateValue.on : .off
            item.toolTip = button.help
            return item
        case .submenu(let title, let enabled, _):
            let item = NSMenuItem()
            item.attributedTitle = Self.attributedText(title)
            item.isEnabled = enabled
            return item
        }
    }

    /// The ⌥ twin of a button row: same key equivalent, shown only while Option is held.
    private func makeAlternate(for alternate: MenuAlternate, primary: NSMenuItem) -> NSMenuItem {
        let item = makeButton(
            alternate.title, alternate.command,
            primary.keyEquivalent.isEmpty ? nil : Character(primary.keyEquivalent))
        item.isAlternate = true
        item.keyEquivalentModifierMask = [.command, .option]
        return item
    }

    private func makeButton(_ title: String, _ command: MenuCommand, _ shortcut: Character?) -> NSMenuItem {
        let item = NSMenuItem(
            title: title, action: #selector(runCommand(_:)),
            keyEquivalent: shortcut.map(String.init) ?? "")
        item.target = self
        item.representedObject = CommandBox(command)
        if shortcut != nil { item.keyEquivalentModifierMask = .command }
        return item
    }

    static func attributedTitle(of entry: MenuEntry) -> NSAttributedString {
        switch entry {
        case .text(let text): return attributedText(text)
        case .separator: return attributedText("")
        case .button(let button): return modelLabel(button)
        case .submenu(let title, _, _): return attributedText(title)
        }
    }

    /// Menu font at the default size, matching how AppKit renders plain menu titles.
    static func attributedText(_ string: String) -> NSAttributedString {
        NSAttributedString(string: string, attributes: [.font: NSFont.menuFont(ofSize: 0)])
    }

    static func isEnabled(of entry: MenuEntry) -> Bool {
        switch entry {
        case .text, .separator: return false
        case .button(let button): return button.enabled
        case .submenu(_, let enabled, _): return enabled
        }
    }

    /// Carries a `MenuCommand` through `representedObject`, which needs an AnyObject.
    public final class CommandBox: NSObject {
        public let command: MenuCommand
        public init(_ command: MenuCommand) { self.command = command }
    }

    @objc private func runCommand(_ sender: NSMenuItem) {
        guard sender.isEnabled, let box = sender.representedObject as? CommandBox else { return }
        onCommand?(box.command)
    }
}
