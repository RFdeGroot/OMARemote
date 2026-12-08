#!/bin/bash
# The DeskHatch look mock-up on the running Plasma session: Breeze controls (qqc2-desktop-style needs a
# QApplication, hence --apptype widget) and Plasma's live colours, fonts and icons.
exec env QT_QUICK_CONTROLS_STYLE=org.kde.desktop qml6 --apptype widget "$(dirname "$(readlink -f "$0")")/Main.qml" "$@"
