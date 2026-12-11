import SwiftUI

struct SettingsView: View {
    @State private var expanded = false

    var body: some View {
        VStack(spacing: 16) {
            Text("Settings")
                .font(AppFont.display(size: 34))
            row("Reading reminders")
            row("Text size")
            row("Night mode")
            // Drift: 15 sitting next to the 17 / 13 the rest of the app uses.
            Text("Version 2.1")
                .font(.system(size: 15))
                .foregroundStyle(Palette.ink.opacity(0.68))
                .padding(.top, 15)
            // A hardcoded colour that is nearly Palette.coral.
            Text("Sign out")
                .foregroundStyle(Color(hex: "FF6C5C"))
                .padding(16)
        }
        .padding(24)
        .animation(.spring(response: 0.4, dampingFraction: 0.8), value: expanded)
    }

    private func row(_ title: String) -> some View {
        HStack {
            Text(title).font(.system(size: 17))
            Spacer()
            Image(systemName: "chevron.right")
                .font(.system(size: 13, weight: .semibold))
        }
        .padding(16)
        .background(Palette.paperWarm, in: RoundedRectangle(cornerRadius: 15))
    }
}
