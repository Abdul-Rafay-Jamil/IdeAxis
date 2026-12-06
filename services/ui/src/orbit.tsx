export function Orbit() {
  return <svg className="orbital-art" viewBox="0 0 760 400" aria-hidden="true" focusable="false">
    <defs>
      <radialGradient id="orbital-atmosphere">
        <stop stopColor="#7250ea" stopOpacity=".48" />
        <stop offset="1" stopColor="#301a78" stopOpacity="0" />
      </radialGradient>
      <radialGradient id="orbital-depth" cx=".43" cy=".35" r=".69">
        <stop stopColor="#171534" />
        <stop offset=".67" stopColor="#221c58" />
        <stop offset=".86" stopColor="#493398" />
        <stop offset="1" stopColor="#a37bea" />
      </radialGradient>
      <linearGradient id="orbital-rim" x1=".15" x2=".88" y1="0" y2="1">
        <stop stopColor="#e4ceff" />
        <stop offset=".29" stopColor="#9265ff" />
        <stop offset=".56" stopColor="#5e4cc6" />
        <stop offset=".83" stopColor="#b277ff" />
        <stop offset="1" stopColor="#f0c7ff" />
      </linearGradient>
      <linearGradient id="orbital-track">
        <stop stopColor="#d6aaff" />
        <stop offset=".55" stopColor="#7655ce" />
        <stop offset="1" stopColor="#ab84ff" />
      </linearGradient>
      <radialGradient id="orbital-reflection" cx=".16" cy=".08" r=".53">
        <stop stopColor="#c7a9ff" stopOpacity=".8" />
        <stop offset=".38" stopColor="#8e63ff" stopOpacity=".38" />
        <stop offset="1" stopColor="#6845c0" stopOpacity="0" />
      </radialGradient>
    </defs>
    <ellipse className="orbital-halo" cx="380" cy="196" rx="280" ry="190" fill="url(#orbital-atmosphere)" />
    <ellipse cx="380" cy="223" rx="314" ry="83" transform="rotate(-12 380 223)" fill="none" stroke="#5a40a0" opacity=".35" />
    <circle className="orbital-rim" cx="380" cy="195" r="155" fill="url(#orbital-depth)" stroke="url(#orbital-rim)" strokeWidth="2" />
    <circle cx="380" cy="195" r="154" fill="url(#orbital-reflection)" />
    <path d="M239 131a155 155 0 0 1 239-55M508 278a155 155 0 0 1-113 71" fill="none" stroke="url(#orbital-rim)" strokeWidth="4" opacity=".8" />
    <g transform="rotate(-13 380 220)">
      <path d="M120 220a260 65 0 0 0 520 0" fill="none" stroke="url(#orbital-track)" opacity=".78" />
    </g>
    <circle className="orbital-particle" r="4.5" fill="#f4e7ff">
      <animateMotion dur="24s" repeatCount="indefinite" path="M120 220a260 65 0 1 0 520 0a260 65 0 1 0-520 0" rotate="auto" />
    </circle>
    <circle className="orbital-particle" r="2.8" fill="#d9beff">
      <animateMotion dur="33s" begin="-19s" repeatCount="indefinite" path="M81 241C190 125 589 114 676 187S303 327 81 241" />
    </circle>
    <circle cx="130" cy="247" r="2.5" fill="#e7ccff" />
    <circle cx="629" cy="165" r="2" fill="#dbc4ff" />
  </svg>;
}
