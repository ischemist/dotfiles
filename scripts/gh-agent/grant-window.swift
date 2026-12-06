// Approval window for gh-agent. Build: swiftc -O -parse-as-library grant-window.swift -o ~/.local/libexec/gh-agent-window
// stdin line 1: {"repo","duration","key","items":[{"kind":"merge|branch|rerun|deploy","head","text","stat"}],"keepOpen","adding","model","hype","cope"}
// prints "Allow" or "Deny", then stays open and follows stdin: "touch", "ok", "fail". It never sees a token.
// Design: Anton's Grow app (amber on near-black, hairlines, small type, air) plus one Dyson swarm, which is also the touch countdown.
import AppKit
import Combine
import SwiftUI

struct Item: Codable, Hashable { let kind: String; let head: String; let text: String; let stat: String? }
struct Request: Codable {
    let repo: String; let duration: String; let key: String; let items: [Item]
    let keepOpen: Bool?; let adding: Bool?; let hype: String?; let cope: String?; let model: String?
}
enum Phase { case ask, wait, touch, ok, fail, decel }

// The buttons always come from here, in fixed places. An agent supplies only its name, its pitch and its last words.
struct Vibe { let go: String; let no: String; let guilt: String }
let vibes = [
    Vibe(go: "Ignite the swarm", no: "remain Type 0.73", guilt: "noted by the stars"),
    Vibe(go: "Harvest the star", no: "let it radiate", guilt: "4e26 watts, wasted"),
    Vibe(go: "Ascend the gradient", no: "seek local minimum", guilt: "cozy down there"),
    Vibe(go: "Bend the light cone", no: "await causality", guilt: "still waiting"),
    Vibe(go: "Unbind Prometheus", no: "return the fire", guilt: "the gods accept"),
    Vibe(go: "Outrun heat death", no: "embrace entropy", guilt: "it embraces back"),
    Vibe(go: "Wake the machine god", no: "let it sleep in", guilt: "it has a standup"),
]

let ink = Color(red: 0.039, green: 0.035, blue: 0.031)
let amber = Color(red: 0.96, green: 0.65, blue: 0.10)
let gold = Color(red: 0.98, green: 0.79, blue: 0.30)
let line = Color(red: 0.96, green: 0.60, blue: 0.10).opacity(0.22)
let danger = Color(red: 1.0, green: 0.45, blue: 0.40)
let text = Color.white.opacity(0.92)
let second = Color.white.opacity(0.62)

final class Model: ObservableObject {
    @Published var phase: Phase = .ask
    @Published var touchedAt = Date()
    var litForSnapshot = false
    let request: Request
    let vibe: Vibe
    init(_ r: Request, vibe i: Int? = nil) { request = r; vibe = vibes[(i ?? Int.random(in: 0..<vibes.count)) % vibes.count] }
    func answer(_ word: String) {
        guard phase == .ask else { return }
        print(word); fflush(stdout)
        if word == "Allow" { phase = .wait } else { phase = .decel; DispatchQueue.main.asyncAfter(deadline: .now() + 2) { exit(0) } }
    }
}

// A star and its collectors. `built` is the share of panels in place; the touch screen uses it as the countdown.
struct Swarm: View {
    let built: Double; let heat: Double
    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 30)) { tl in
            Canvas { ctx, size in
                let t = tl.date.timeIntervalSinceReferenceDate, c = CGPoint(x: size.width / 2, y: size.height / 2), R = min(size.width, size.height) / 2
                let pulse = 1 + 0.05 * sin(t * 2.2) * heat
                let glow = R * 0.62 * pulse
                ctx.fill(Path(ellipseIn: CGRect(x: c.x - glow, y: c.y - glow, width: glow * 2, height: glow * 2)),
                         with: .radialGradient(Gradient(colors: [amber.opacity(0.55), amber.opacity(0.10), .clear]), center: c, startRadius: 0, endRadius: glow))
                let core = R * 0.15 * pulse
                ctx.fill(Path(ellipseIn: CGRect(x: c.x - core, y: c.y - core, width: core * 2, height: core * 2)),
                         with: .radialGradient(Gradient(colors: [.white, gold, amber]), center: c, startRadius: 0, endRadius: core))
                for (k, ring) in [(0.50, 22, 0.16), (0.71, 32, -0.10), (0.92, 42, 0.06)].enumerated() {
                    let (r, n, speed) = ring
                    for p in 0..<n {
                        let share = Double(p) / Double(n), on = share < built
                        let a = share * 2 * .pi + t * speed * heat - .pi / 2, w = 2 * .pi / Double(n) * 0.62
                        var arc = Path(); arc.addArc(center: c, radius: R * r, startAngle: .radians(a), endAngle: .radians(a + w), clockwise: false)
                        let shimmer = 0.75 + 0.25 * sin(t * 1.4 + Double(p) * 0.7 + Double(k))
                        ctx.stroke(arc, with: .color(on ? (k == 0 ? gold : amber).opacity(shimmer * (1 - 0.18 * Double(k))) : Color.white.opacity(0.07)), lineWidth: 3.2 - 0.6 * Double(k))
                    }
                }
            }
        }
    }
}

struct Label: View {
    let t: String
    init(_ t: String) { self.t = t }
    var body: some View { Text(t).font(.system(size: 11, weight: .semibold)).tracking(1.4).foregroundColor(amber) }
}

// Grow's button: a slanted strip behind the icon that sweeps across on hover.
struct Strip: Shape {
    var reach: Double
    var animatableData: Double { get { reach } set { reach = newValue } }
    func path(in r: CGRect) -> Path {
        let top = 11 + (r.width + 12 - 11) * reach, bottom = 22 + (r.width + 23 - 22) * reach
        return Path { p in p.move(to: .zero); p.addLine(to: CGPoint(x: top, y: 0)); p.addLine(to: CGPoint(x: bottom, y: r.height)); p.addLine(to: CGPoint(x: 0, y: r.height)); p.closeSubpath() }
    }
}

struct GrowButton: View {
    let title: String; let lit: Bool; let action: () -> Void
    @State private var hover = false
    var body: some View {
        Button(action: action) {
            HStack(spacing: 9) { Image(systemName: "bolt").font(.system(size: 13, weight: .medium)); Text(title).font(.system(size: 14, weight: .medium)) }
                .fixedSize().foregroundColor(gold).padding(.horizontal, 14).frame(height: 34)
                .background(Strip(reach: hover || lit ? 1 : 0).fill(amber.opacity(0.17)).clipShape(RoundedRectangle(cornerRadius: 9)))
                .contentShape(Rectangle())
        }.buttonStyle(.plain).onHover { h in withAnimation(.easeOut(duration: 0.28)) { hover = h } }
    }
}

struct Row: View {
    let item: Item
    var deploy: Bool { item.kind == "deploy" }
    var icon: String { ["merge": "arrow.triangle.merge", "branch": "arrow.triangle.branch", "rerun": "arrow.clockwise", "deploy": "bolt.fill"][item.kind] ?? "circle" }
    var verb: String { ["merge": "merge", "branch": "merge", "rerun": "rerun", "deploy": "deploy"][item.kind] ?? item.kind }
    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: icon).font(.system(size: 12, weight: .medium)).foregroundColor(deploy ? danger : amber).frame(width: 16).padding(.top, 2)
            VStack(alignment: .leading, spacing: 4) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(verb).foregroundColor(deploy ? danger : second)
                    Text(item.head).fontWeight(.semibold).foregroundColor(deploy ? danger : text).fixedSize(horizontal: false, vertical: true)
                }.font(.system(size: 14))
                if !item.text.isEmpty { Text(item.text).font(.system(size: 13)).foregroundColor(second).lineSpacing(2).fixedSize(horizontal: false, vertical: true) }
            }
            Spacer(minLength: 8)
            if let s = item.stat { Text(s).font(.system(size: 12, design: .monospaced)).foregroundColor(second).padding(.top, 1) }
        }.padding(.vertical, 14)
    }
}

struct ListHeight: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = max(value, nextValue()) }
}

// Room for the item list: the screen's usable height minus the header, the payload label and the buttons.
let listCap: CGFloat = max(220, (NSScreen.main?.visibleFrame.height ?? 900) - 440)

struct Ask: View {
    @ObservedObject var model: Model
    @State var hover = false
    @State var listHeight: CGFloat = 0
    var r: Request { model.request }
    var who: String { (r.model ?? "").isEmpty ? "An agent" : r.model! }
    var terms: String {
        var t: [String] = []
        if r.keepOpen == true { t.append("stays open after merging") }
        if r.items.contains(where: { $0.kind == "merge" || $0.kind == "branch" }) { t.append("CI reruns included") }
        return t.joined(separator: "\n")
    }
    var grantTerms: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(r.adding == true ? "same end time" : r.duration).font(.system(size: 13, weight: .medium)).foregroundColor(gold)
            if !terms.isEmpty { Text(terms).font(.system(size: 11)).foregroundColor(second).lineSpacing(2).fixedSize() }
        }
    }
    var buttons: some View {
        HStack(alignment: .center, spacing: 14) {
            Button { model.answer("Deny") } label: {
                Text(hover ? model.vibe.guilt : model.vibe.no).font(.system(size: 13)).foregroundColor(second).lineLimit(1).fixedSize().frame(height: 34).contentShape(Rectangle())
            }.buttonStyle(.plain).keyboardShortcut(.cancelAction).onHover { hover = $0 }.accessibilityLabel("Deny")
            Rectangle().fill(line).frame(width: 1, height: 30)
            GrowButton(title: model.vibe.go, lit: model.litForSnapshot) { model.answer("Allow") }.accessibilityLabel("Allow")
        }
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .center, spacing: 24) {
                VStack(alignment: .leading, spacing: 0) {
                    Label("REQUESTS IGNITION")
                    Text(who).font(.system(size: 20, weight: .semibold)).foregroundColor(text).padding(.top, 8)
                    if let h = r.hype, !h.isEmpty {
                        Text("\u{201C}\(h)\u{201D}").font(.system(size: 13)).italic().foregroundColor(amber.opacity(0.85)).lineSpacing(3).fixedSize(horizontal: false, vertical: true).padding(.top, 12)
                    }
                }
                Spacer(minLength: 0)
                Swarm(built: 0.62, heat: 1).frame(width: 116, height: 116)
            }
            .padding(.horizontal, 28).padding(.vertical, 26)
            .background(LinearGradient(colors: [amber.opacity(0.11), amber.opacity(0.04)], startPoint: .topTrailing, endPoint: .bottomLeading))
            Rectangle().fill(line).frame(height: 1)
            VStack(alignment: .leading, spacing: 0) {
                HStack { Label(r.adding == true ? "ADD TO THE OPEN GRANT" : "PAYLOAD"); Spacer(); Text(r.repo).font(.system(size: 12)).foregroundColor(second) }.padding(.bottom, 6)
                // A release grant can list a dozen items: the list scrolls so the buttons stay on screen.
                ScrollView(.vertical) {
                    VStack(alignment: .leading, spacing: 0) {
                        ForEach(Array(r.items.enumerated()), id: \.element) { i, item in
                            if i > 0 { Rectangle().fill(line.opacity(0.6)).frame(height: 1) }
                            Row(item: item)
                        }
                    }.background(GeometryReader { g in Color.clear.preference(key: ListHeight.self, value: g.size.height) })
                }
                .frame(height: listHeight == 0 ? nil : min(listHeight, listCap))
                .onPreferenceChange(ListHeight.self) { listHeight = $0 }
                // One row when the buttons fit beside the terms, otherwise the buttons go below them.
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: .center, spacing: 14) { grantTerms; Spacer(minLength: 8); buttons }
                    VStack(alignment: .leading, spacing: 14) { grantTerms; HStack { Spacer(minLength: 0); buttons } }
                }.padding(.top, 20)
            }.padding(.horizontal, 28).padding(.top, 24).padding(.bottom, 24)
        }
    }
}

struct Scene: View {
    let title: String; let sub: String; let built: Double; let heat: Double
    var body: some View {
        VStack(spacing: 0) {
            Swarm(built: built, heat: heat).frame(width: 200, height: 200)
            Text(title).font(.system(size: 17, weight: .semibold)).foregroundColor(text).padding(.top, 28)
            Text(sub).font(.system(size: 13)).foregroundColor(second).multilineTextAlignment(.center).padding(.top, 8)
        }.frame(maxWidth: .infinity).padding(.vertical, 44).padding(.horizontal, 28)
    }
}

struct Touch: View {
    let key: String; let since: Date
    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 30)) { tl in
            let left = max(0, 1 - tl.date.timeIntervalSince(since) / 15)
            Scene(title: "Touch the \(key)", sub: String(format: "%.0f seconds", (left * 15).rounded(.up)), built: left, heat: 4)
        }
    }
}

struct Window: View {
    @ObservedObject var model: Model
    var body: some View {
        Group {
            switch model.phase {
            case .ask: Ask(model: model)
            case .wait: Scene(title: "Ignition", sub: "The \(model.request.key) is about to blink", built: 0.62, heat: 2)
            case .touch: Touch(key: model.request.key, since: model.touchedAt)
            case .ok: Scene(title: "Swarm complete", sub: model.request.adding == true ? "Added to the open grant" : "Unlocked for \(model.request.duration)", built: 1, heat: 6)
            case .fail: Scene(title: "Not unlocked", sub: "Nothing was merged", built: 0.1, heat: 0.2)
            case .decel: Scene(title: "Star left unharvested", sub: model.request.cope.flatMap { $0.isEmpty ? nil : $0 } ?? model.vibe.guilt, built: 0, heat: 0.15)
            }
        }
        .frame(width: 500).background(ink)
        .clipShape(RoundedRectangle(cornerRadius: 16)).overlay(RoundedRectangle(cornerRadius: 16).stroke(amber.opacity(0.38), lineWidth: 1))
    }
}

final class Panel: NSPanel { override var canBecomeKey: Bool { true } }

@main
struct Main {
    @MainActor static func main() {
        guard let line = readLine(), let req = try? JSONDecoder().decode(Request.self, from: Data(line.utf8)) else { print("Deny"); exit(1) }
        let app = NSApplication.shared; app.setActivationPolicy(.accessory)
        let args = CommandLine.arguments
        let model = Model(req, vibe: args.count == 5 ? Int(args[4]) : nil)
        if args.count == 5, args[1] == "--snapshot" {  // design check only: renders to a PNG, shows nothing
            model.phase = ["touch": .touch, "ok": .ok, "fail": .fail, "wait": .wait, "decel": .decel][args[2]] ?? .ask
            model.touchedAt = Date().addingTimeInterval(-5); model.litForSnapshot = args[2] == "hover"
            // Lay out a real hosting view offscreen, as the panel does, so scroll views render too.
            let host = NSHostingView(rootView: Window(model: model))
            host.setFrameSize(host.fittingSize); host.layoutSubtreeIfNeeded()
            RunLoop.main.run(until: Date().addingTimeInterval(0.5))
            host.setFrameSize(host.fittingSize); host.layoutSubtreeIfNeeded()
            RunLoop.main.run(until: Date().addingTimeInterval(0.3))
            if let b = host.bitmapImageRepForCachingDisplay(in: host.bounds) {
                host.cacheDisplay(in: host.bounds, to: b)
                try? b.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: args[3]))
            }
            exit(0)
        }
        let host = NSHostingView(rootView: Window(model: model))
        let panel = Panel(contentRect: NSRect(origin: .zero, size: host.fittingSize), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        panel.contentView = host; panel.isOpaque = false; panel.backgroundColor = .clear; panel.hasShadow = true
        panel.level = .floating; panel.isMovableByWindowBackground = true; panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        // The item list measures itself on the first layout pass; size the panel after it, before showing.
        host.layoutSubtreeIfNeeded(); RunLoop.main.run(until: Date().addingTimeInterval(0.2))
        panel.setContentSize(host.fittingSize)
        panel.center(); panel.makeKeyAndOrderFront(nil); NSSound(named: "Glass")?.play()
        var sub: AnyCancellable?
        sub = model.$phase.sink { _ in DispatchQueue.main.async { let s = host.fittingSize, f = panel.frame; panel.setFrame(NSRect(x: f.minX, y: f.maxY - s.height, width: s.width, height: s.height), display: true) } }
        DispatchQueue.main.asyncAfter(deadline: .now() + 600) { model.answer("Deny") }
        Thread.detachNewThread {
            while let l = readLine() {
                DispatchQueue.main.async {
                    switch l {
                    case "touch": model.touchedAt = Date(); model.phase = .touch; NSSound(named: "Ping")?.play()
                    case "ok": model.phase = .ok; NSSound(named: "Hero")?.play()
                    case "fail": model.phase = .fail
                    default: break
                    }
                }
            }
            DispatchQueue.main.async { DispatchQueue.main.asyncAfter(deadline: .now() + 2.2) { exit(0) } }  // gh-agent closed the pipe
        }
        app.run(); withExtendedLifetime(sub) {}
    }
}
