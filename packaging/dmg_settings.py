# Settings for dmgbuild: the Finder window shown when Tunescoop.dmg opens.
# The app sits on the left and a link to /Applications on the right, so it
# can be dragged across to install. No background image: Finder draws icon
# labels white in Dark Mode and black in Light Mode, and the system
# background keeps them readable in both.
import os.path

app = defines["app"]  # noqa: F821 (dmgbuild provides `defines`)
app_name = os.path.basename(app)

files = [app]
icon = defines["icon"]  # noqa: F821 (the volume icon)
symlinks = {"Applications": "/Applications"}

format = "ULFO"
filesystem = "HFS+"

default_view = "icon-view"
window_rect = ((200, 200), (540, 300))
icon_size = 128
text_size = 13
icon_locations = {
    app_name: (140, 130),
    "Applications": (400, 130),
}
