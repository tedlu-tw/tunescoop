import SwiftUI

/// One song added this session.
struct ScoopRow: View {
    let scoop: Scoop

    var body: some View {
        HStack(spacing: Theme.Spacing.m) {
            AsyncImage(url: scoop.coverURL) { phase in
                if let image = phase.image {
                    image.resizable().scaledToFill()
                } else {
                    ZStack {
                        Rectangle().fill(.quaternary)
                        Image(systemName: "music.note")
                            .foregroundStyle(.tertiary)
                    }
                }
            }
            .frame(width: 40, height: 40)
            .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.artwork, style: .continuous))

            VStack(alignment: .leading, spacing: 2) {
                Text(scoop.title)
                    .fontWeight(.medium)
                    .lineLimit(1)
                Text(scoop.artist)
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            Spacer(minLength: 0)
            Image(systemName: "checkmark.circle.fill")
                .foregroundStyle(Theme.accent)
                .imageScale(.medium)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(scoop.title) by \(scoop.artist), added")
    }
}
