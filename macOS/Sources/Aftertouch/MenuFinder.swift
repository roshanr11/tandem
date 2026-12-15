import BarCore
import SwiftUI

/// Emptied on close, any change of selection or an attempt to connect.
/// A menu lookup never becomes an instruction in the main composition.
struct MenuFinder: View {
  let choice: Choice
  let announce: (String?) -> Void
  @State private var open = false
  @State private var words = ""
  @State private var ticket: UUID?
  @State private var hits: [MenuIndex.Match] = []
  @State private var note = ""
  @FocusState private var focused: Bool

  private func clear() {
    ticket = nil
    hits = []
    note = ""
  }

  private func search() {
    guard ticket == nil, !words.trimmingCharacters(in: .whitespaces).isEmpty else { return }
    clear()
    ticket = UUID()
  }

  var body: some View {
    VStack(alignment: .leading, spacing: 9) {
      Button {
        open.toggle()
        clear()
        words = ""
        focused = open
      } label: {
        Label(
          open ? "Close search" : "Find a menu command",
          systemImage: open ? "xmark" : "magnifyingglass")
      }
      .buttonStyle(ActionButton(compact: true))
      .accessibilityIdentifier("menu.toggle")
      .accessibilityHint("Look up command names locally. No menu will open.")
      if open {
        Text(
          "Search common English commands in \(choice.app)’s menus. Stays on this Mac. Nothing will run."
        )
        .fixedSize(horizontal: false, vertical: true).foregroundStyle(.secondary)
        HStack {
          TextField(
            "Try “check my spelling”",
            text: Binding(
              get: { words },
              set: {
                clear()
                words = $0
              })
          )
          .textFieldStyle(.plain).focused($focused)
          .disableAutocorrection(true)
          .onSubmit(search)
          .onAppear { focused = true }
          .accessibilityLabel("Menu command or task")
          .accessibilityIdentifier("menu.query")
          .padding(10).background(.black.opacity(0.32), in: RoundedRectangle(cornerRadius: 10))
          .overlay(
            RoundedRectangle(cornerRadius: 10).stroke(focused ? Color.sea : .white.opacity(0.25)))
          if ticket != nil {
            Button("Cancel", action: clear).buttonStyle(ActionButton(compact: true))
          } else {
            Button("Find", action: search)
              .buttonStyle(ActionButton(tint: .sea, compact: true))
              .disabled(words.trimmingCharacters(in: .whitespaces).isEmpty)
              .accessibilityIdentifier("menu.find")
          }
        }
        if ticket != nil {
          Text("Checking menu names…").foregroundStyle(Color.sea)
        } else {
          ForEach(hits, id: \.self) { match in
            VStack(alignment: .leading, spacing: 4) {
              Text(verbatim: match.title).fontWeight(.semibold).foregroundStyle(Color.sea)
              Text(verbatim: match.hint)
            }.fixedSize(horizontal: false, vertical: true)
              .accessibilityElement(children: .combine)
          }
          if !note.isEmpty {
            Text(note).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
          }
        }
      }
    }
    .task(id: ticket) {
      guard let id = ticket else { return }
      let query = words
      let status: String
      let matches: [MenuIndex.Match]
      do {
        matches = try await MenuLookup.find(query, in: choice)
        status =
          matches.isEmpty
          ? "I couldn’t verify that path. Try a specific command or direction. Some apps hide closed menus."
          : "Open the menu yourself when you’re ready. Some items may be dimmed."
      } catch is CancellationError {
        return
      } catch FlowError.invalid {
        matches = []
        status = "Try a short English command like “select everything”."
      } catch {
        matches = []
        status = "I couldn’t check those menus. Bring the same window forward and try again."
      }
      guard !Task.isCancelled, open, ticket == id, words == query else { return }
      hits = matches
      note = status
      ticket = nil
      announce(matches.first?.title ?? status)
    }
    .onDisappear {
      clear()
      words = ""
      open = false
    }
  }
}
