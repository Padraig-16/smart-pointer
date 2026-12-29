#!/bin/sh
# Copy the Pi application to the Pi and start it as a systemd service.
set -eu
PI=${PI:-darren@192.168.2.2}
cd "$(dirname "$0")"

# The Pi and the Mac application use the same token.
[ -f .sp-token ] || (umask 077 && openssl rand -hex 16 > .sp-token)

ssh "$PI" 'mkdir -p ~/sp-pi'
scp -q app.py index.html sp-pi.service "$PI":sp-pi/
printf 'SP_TOKEN=%s\n' "$(cat .sp-token)" | ssh "$PI" 'umask 077 && cat > ~/sp-pi/token.env'
ssh "$PI" 'sed "s|@USER@|$(id -un)|; s|@HOME@|$HOME|" ~/sp-pi/sp-pi.service | sudo tee /etc/systemd/system/sp-pi.service >/dev/null &&
    sudo systemctl daemon-reload && sudo systemctl enable sp-pi && sudo systemctl restart sp-pi'
echo "Browser sign-in: http://${PI#*@}:8000/?token=$(cat .sp-token)"
