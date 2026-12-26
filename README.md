# L.U.T.E
**L**EVK1NG's **U**nified **T**heme **E**ditor is a unified tool to change the themes of all your desktop apps. Each theme is a single JSONC file, that defines behaviours for all your favorite desktop apps. And if it doesn't support YOUR fav app, you can contribute by adding support for it!  
#### Currently supported apps (a.k.a. plugins): [^2]
- [Kitty terminal emulator](https://sw.kovidgoyal.net/kitty/) [^1]
- [Hyprland wayland compositor](https://hypr.land) [^1]
- [Quickshell toolkit](https://quickshell.org) [^1]
- [Neovim](https://neovim.io) [^1]
- [Vivaldi browser](https://vivaldi.com) [^1]
- [GTK 3 and GTK 4](https://www.gtk.org) [^1]
- LUTE's own CLI [^1]

#### Potential future plugins (they might or might not get implementations one day...):  
- Qt / Kvantum
- Other browsers
- Other terminals (foot, alacritty, ghostty, GNOME terminal, Konsole)
- Other WMs
- VSCode
- TTYs
- Spicetify somehow

#### What will NOT be supported:  
- Windows-only apps.

## Installation
Run `pipx install "git+https://github.com/xLEVK1NGx/lute.git"` to install. Should work on any distro (99%) and maybe on mac idk. 

Themes are not installed by pipx; put theme JSONC files in `~/.config/lute/themes/` (or `$XDG_CONFIG_HOME/lute/themes/`).

## Contributing
Open Issues to discuss whether your feature may or may not be added, and if yes, you can start coding your plugin. Please only write plugins. The core lute behaviour is managed by me, and any core-changing pull requests will not be accepted.  



[^1]: keep in mind that this software is an early alpha so an app being "supported" means that it MOSTLY works.
[^2]: LUTE's code was AI-assisted, and AI-generated plugins (not all were written by AI!) were human-reviewed.
