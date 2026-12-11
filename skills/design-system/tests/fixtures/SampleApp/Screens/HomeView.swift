import SwiftUI

struct HomeView: View {
    @State private var open = false

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Good evening")
                .font(AppFont.display(size: 40))
                .foregroundStyle(Palette.ink)
            Text("Pick up where you left off.")
                .font(.system(size: 17))
                .foregroundStyle(Palette.ink.opacity(0.7))
            BookCard(title: "The Long Way Round")
            BookCard(title: "Small Hours")
            Button("Continue reading") {
                withAnimation(.easeOut(duration: 0.3)) { open.toggle() }
            }
            .font(.system(size: 17, weight: .semibold))
            .padding(.horizontal, 24)
            .padding(.vertical, 12)
            .background(Palette.coral, in: Capsule())
        }
        .padding(24)
        .background(Palette.paper)
    }
}

struct BookCard: View {
    var title: String

    var body: some View {
        HStack(spacing: 12) {
            RoundedRectangle(cornerRadius: 8)
                .fill(Palette.teal)
                .frame(width: 48, height: 64)
            VStack(alignment: .leading, spacing: 4) {
                Text(title)
                    .font(.system(size: 17, weight: .semibold))
                Text("Chapter 4")
                    .font(.system(size: 13))
                    .foregroundStyle(.black.opacity(0.5))
            }
        }
        .padding(16)
        .background(.white, in: RoundedRectangle(cornerRadius: 16))
        .shadow(color: .black.opacity(0.12), radius: 12, x: 0, y: 6)
    }
}
