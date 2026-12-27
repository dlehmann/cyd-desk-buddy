#!/bin/sh
# Sets up Ctrl + Volume Up / Down in KDE Plasma 6 to switch the pages of the display.
set -eu

apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
# Qt key codes: Ctrl = 0x04000000, Volume Up = 0x01000072, Volume Down = 0x01000070
next_key=$((0x05000072))
previous_key=$((0x05000070))

kglobalaccel() {
    busctl --user call org.kde.kglobalaccel /kglobalaccel org.kde.KGlobalAccel "$@"
}

owner() {
    kglobalaccel globalShortcutsByKey '(ai)(i)' 4 "$1" 0 0 0 0
}

# Arguments: file name, title, signal, key
create() {
    case $(owner "$4") in
        *" 0" | *"$1"*) ;;
        *) echo "The keys for \"$2\" are already in use: $(owner "$4")" >&2; exit 1 ;;
    esac
    mkdir -p "$apps"
    cat > "$apps/$1" <<EOF
[Desktop Entry]
Type=Application
Name=$2
Exec=systemctl --user kill --kill-whom=main --signal=$3 cyd-pc-status.service
Icon=video-display
NoDisplay=true
StartupNotify=false
X-KDE-GlobalAccel-CommandShortcut=true
EOF
}

# Arguments: file name, title, key. KDE needs a moment to notice new files, so this is repeated until it works.
register() {
    for _ in 1 2 3 4 5; do
        kglobalaccel doRegister as 4 "$1" _launch "$2" "$2"
        # Flags: 2 = active, 4 = replace a stored shortcut
        kglobalaccel setShortcutKeys 'asa(ai)u' 4 "$1" _launch "$2" "$2" 1 4 "$3" 0 0 0 6 > /dev/null
        sleep 1
        case $(owner "$3") in *"$1"*) return ;; esac
    done
    echo "KDE did not accept the shortcut for \"$2\"" >&2
    exit 1
}

create cyd-next-page.desktop "CYD: next page" SIGUSR1 "$next_key"
create cyd-previous-page.desktop "CYD: previous page" SIGUSR2 "$previous_key"
kbuildsycoca6 2> /dev/null || true
register cyd-next-page.desktop "CYD: next page" "$next_key"
register cyd-previous-page.desktop "CYD: previous page" "$previous_key"
echo "Ctrl + Volume Up: next page, Ctrl + Volume Down: previous page"
