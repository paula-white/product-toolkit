import SwiftUI

struct StreakGlow: View {
    var body: some View {
        Circle()
            .fill(Palette.glow)
            .blur(radius: 24)
    }
}
