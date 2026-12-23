<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512">
  <title>OMARemote</title>
  <desc>A computer screen on a stand in the main color, its frame open on the left where an arrow in the highlight goes in, each piece with a hard shadow.</desc>
  <defs>
    <linearGradient id="main" gradientUnits="userSpaceOnUse" x1="92" y1="86" x2="428" y2="416">
      <stop stop-color="{{ icon_main }}"/>
      <stop offset="1" stop-color="{{ icon_main_end }}"/>
    </linearGradient>
  </defs>
  <g transform="translate(256 256) scale(1.2) translate(-250 -256)">
    <!-- The stand. -->
    <rect x="240" y="344" width="40" height="52" rx="0" fill="{{ icon_shadow }}" transform="translate(0 6)"/>
    <rect x="240" y="344" width="40" height="52" rx="0" fill="url(#main)"/>
    <rect x="168" y="386" width="184" height="30" rx="15" fill="{{ icon_shadow }}" transform="translate(0 8)"/>
    <rect x="168" y="386" width="184" height="30" rx="15" fill="url(#main)"/>
    <!-- The screen behind the frame. -->
    <rect x="112" y="106" width="296" height="228" rx="20" fill="{{ icon_body }}"/>
    <rect x="112" y="106" width="296" height="228" rx="20" fill="{{ icon_edge }}" fill-opacity=".45"/>
    <!-- The frame, open on the left. -->
    <path d="M112 160V126Q112 106 132 106H388Q408 106 408 126V314Q408 334 388 334H132Q112 334 112 314V280" fill="none" stroke="{{ icon_shadow }}" stroke-width="40" stroke-linecap="round" stroke-linejoin="round" transform="translate(0 8)"/>
    <path d="M112 160V126Q112 106 132 106H388Q408 106 408 126V314Q408 334 388 334H132Q112 334 112 314V280" fill="none" stroke="url(#main)" stroke-width="40" stroke-linecap="round" stroke-linejoin="round"/>
    <!-- The arrow: into another machine. -->
    <path d="M80 220H300M242 162L300 220L242 278" fill="none" stroke="{{ icon_shadow }}" stroke-width="42" stroke-linecap="round" stroke-linejoin="round" transform="translate(0 8)"/>
    <path d="M80 220H300M242 162L300 220L242 278" fill="none" stroke="{{ icon_mark }}" stroke-width="42" stroke-linecap="round" stroke-linejoin="round"/>
  </g>
</svg>
