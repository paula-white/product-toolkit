import SwiftUI

/// A badge for a feature that isn't switched on yet.
struct BetaBadge: View {
    var body: some View {
        Text("Beta")
            .font(.system(size: 9))
            .foregroundStyle(Color(hex: "#123456"))
    }
}
