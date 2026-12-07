import SwiftUI

/// One song added (or, without Spotify, found) this session.
struct ScoopRow: View {
    let scoop: Scoop
    /// Opens a Spotify search for a song that was only listed.
    let onOpen: () -> Void

    private var accessibilityText: String {
        var text = "\(scoop.title) by \(scoop.artist), \(scoop.wasAdded ? "added" : "found")"
        if let note = scoop.note, !scoop.wasAdded { text += ", \(note)" }
        return text
    }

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
            if let note = scoop.note, !scoop.wasAdded {
                Text(note)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .fixedSize()
            }
            if scoop.wasAdded {
                Image(systemName: "checkmark.circle.fill")
                    .foregroundStyle(Theme.accent)
                    .imageScale(.medium)
            } else {
                Button(action: onOpen) {
                    Image(systemName: "arrow.up.forward.app")
                        .foregroundStyle(Theme.accent)
                        .imageScale(.large)
                }
                .buttonStyle(.plain)
                .help("Search for this song in Spotify")
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(accessibilityText)
        .accessibilityAction(named: "Search in Spotify") {
            if !scoop.wasAdded { onOpen() }
        }
    }
}
