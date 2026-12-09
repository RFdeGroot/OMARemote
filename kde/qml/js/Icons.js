.pragma library

// One theme icon per protocol, all generic Breeze names (nothing app-branded).
function protocol(p) {
    return p === "ssh" ? "utilities-terminal"
         : p === "vnc" ? "video-display"
         : p === "gliff" ? "network-server"
         : "computer"
}
