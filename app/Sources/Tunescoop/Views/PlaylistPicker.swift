import SwiftUI

/// Compact row showing the target playlist; opens a menu of playlists the
/// user can add to.
struct PlaylistPicker: View {
    let playlists: [PlaylistItem]
    @Binding var selectedID: String?
    let enabled: Bool
    let onRefresh: () -> Void

    private var selectedName: String {
        playlists.first { $0.id == selectedID }?.name
            ?? (playlists.isEmpty ? "Loading playlists…" : "Choose a playlist")
    }

    var body: some View {
        Menu {
            ForEach(playlists) { item in
                Button {
                    selectedID = item.id
                } label: {
                    if item.id == selectedID {
                        Label(title(for: item), systemImage: "checkmark")
                    } else {
                        Text(title(for: item))
                    }
                }
            }
            Divider()
            Button("Refresh Playlists", action: onRefresh)
        } label: {
            HStack(spacing: Theme.Spacing.s) {
                Image(systemName: "music.note.list")
                    .foregroundStyle(.secondary)
                Text(selectedName)
                    .lineLimit(1)
                    .truncationMode(.tail)
                Spacer(minLength: Theme.Spacing.s)
                Image(systemName: "chevron.up.chevron.down")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            .padding(.horizontal, Theme.Spacing.m)
            .padding(.vertical, Theme.Spacing.s + 2)
            .contentShape(Rectangle())
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .card(radius: Theme.Radius.chip)
        .disabled(!enabled || playlists.isEmpty)
        .opacity(enabled ? 1 : 0.6)
        .accessibilityLabel("Playlist")
        .accessibilityValue(selectedName)
    }

    private func title(for item: PlaylistItem) -> String {
        if let count = item.trackCount { return "\(item.name) (\(count))" }
        return item.name
    }
}
