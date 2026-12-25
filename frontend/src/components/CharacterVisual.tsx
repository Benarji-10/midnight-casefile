import { useState, type CSSProperties } from "react";
import { cx } from "../lib/format";

const REAL_PORTRAITS = new Set(["hero", "meera", "kabir"]);

const FILE_NAME: Record<string, string> = {
  hero: "aryan",
  meera: "meera",
  kabir: "kabir",
  rhea: "rhea",
  devraj: "devraj",
  nikhil: "nikhil",
  vikramaditya: "vikramaditya",
  ananya: "ananya",
};

interface CharacterVisualProps {
  id: string;
  name: string;
  color: string;
  className?: string;
  speaking?: boolean;
}

/**
 * Renders the stylized animated portrait for any character.
 * Officers use the generated neo-noir JPGs directly; case characters check `/assets/<id>.jpg` first
 * and seamlessly render bespoke animated cel-shaded noir SVG portraits if no custom image file is present.
 */
export function CharacterVisual({ id, name, color, className, speaking = false }: CharacterVisualProps) {
  const [imgFailed, setImgFailed] = useState(false);
  const file = FILE_NAME[id];
  const tryImg = !!file && !imgFailed && (REAL_PORTRAITS.has(id) || true);
  const style = { "--c": color } as CSSProperties;

  if (tryImg && REAL_PORTRAITS.has(id)) {
    return (
      <div className={cx("char-vis", speaking && "char-vis-speaking", className)} style={style}>
        <img
          src={`/assets/${file}.jpg`}
          alt={name}
          className="char-vis-img"
          onError={() => setImgFailed(true)}
          draggable={false}
        />
      </div>
    );
  }

  if (tryImg && file && !REAL_PORTRAITS.has(id)) {
    return (
      <div className={cx("char-vis", speaking && "char-vis-speaking", className)} style={style}>
        <NoirPortraitSvg id={id} color={color} name={name} />
        <img
          src={`/assets/${file}.jpg`}
          alt={name}
          className="char-vis-img char-vis-overlay"
          style={{ display: "none" }}
          onLoad={(e) => {
            e.currentTarget.style.display = "block";
          }}
          onError={(e) => {
            e.currentTarget.remove();
            setImgFailed(true);
          }}
          draggable={false}
        />
      </div>
    );
  }

  return (
    <div className={cx("char-vis", speaking && "char-vis-speaking", className)} style={style}>
      <NoirPortraitSvg id={id} color={color} name={name} />
    </div>
  );
}

/** Distinct cel-shaded neo-noir SVG portraits for each case character (zero blank placeholders). */
function NoirPortraitSvg({ id, color, name }: { id: string; color: string; name: string }) {
  const gradId = `g-${id}`;
  const rimId = `r-${id}`;
  return (
    <svg viewBox="0 0 240 300" className="char-vis-svg" role="img" aria-label={name}>
      <defs>
        <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#141c28" />
          <stop offset="55%" stopColor="#0c1119" />
          <stop offset="100%" stopColor="#06080d" />
        </linearGradient>
        <radialGradient id={rimId} cx="50%" cy="30%" r="58%">
          <stop offset="0%" stopColor={color} stopOpacity="0.46" />
          <stop offset="58%" stopColor={color} stopOpacity="0.09" />
          <stop offset="100%" stopColor="#05070c" stopOpacity="0" />
        </radialGradient>
      </defs>

      <rect width="240" height="300" fill={`url(#${gradId})`} />
      <rect width="240" height="300" fill={`url(#${rimId})`} />

      {/* Subtle neo-noir rain/grid lines */}
      <g stroke={color} strokeOpacity="0.12" strokeWidth="1">
        <line x1="28" y1="0" x2="8" y2="300" />
        <line x1="94" y1="0" x2="74" y2="300" />
        <line x1="176" y1="0" x2="156" y2="300" />
        <line x1="224" y1="0" x2="204" y2="300" />
      </g>

      {id === "rhea" && (
        <g>
          {/* Tailored blazer & shoulders */}
          <path d="M24 300 C30 226 68 192 120 192 C172 192 210 226 216 300 Z" fill="#182130" stroke={color} strokeWidth="2" strokeOpacity="0.7" />
          <path d="M98 192 L120 250 L142 192 Z" fill="#cbd5e1" fillOpacity="0.88" />
          <path d="M98 192 L76 230 L120 300 L164 230 L142 192" fill="#111827" stroke="#334155" strokeWidth="1.5" />
          {/* Neck */}
          <rect x="104" y="156" width="32" height="44" rx="10" fill="#c98e6a" />
          {/* Hair back */}
          <path d="M62 114 C58 58 88 38 120 38 C154 38 184 58 178 124 L182 178 C166 184 150 176 144 166 L96 166 C90 176 74 184 58 178 Z" fill="#0d1117" />
          {/* Face */}
          <ellipse cx="120" cy="116" rx="40" ry="50" fill="#d49b76" stroke="#8a5a3c" strokeWidth="1.5" />
          {/* Hair swoop */}
          <path d="M80 100 C82 62 108 50 144 58 C164 62 162 88 158 104 C150 82 122 72 80 100 Z" fill="#11161f" />
          {/* Sharp eyes & brows */}
          <path d="M94 106 L111 104 M129 104 L146 106" stroke="#181214" strokeWidth="3.2" strokeLinecap="round" />
          <ellipse cx="103" cy="114" rx="6" ry="3.2" fill="#111" />
          <ellipse cx="137" cy="114" rx="6" ry="3.2" fill="#111" />
          <path d="M120 116 L116 132 L124 134" fill="none" stroke="#996144" strokeWidth="2" strokeLinecap="round" />
          <path d="M107 146 Q120 152 133 145" fill="none" stroke="#8c3b3c" strokeWidth="3" strokeLinecap="round" />
          {/* Rim highlight */}
          <path d="M80 112 Q78 148 102 162" fill="none" stroke={color} strokeWidth="2.5" strokeOpacity="0.85" />
        </g>
      )}

      {id === "devraj" && (
        <g>
          {/* Security uniform */}
          <path d="M16 300 C24 222 64 190 120 190 C176 190 216 222 224 300 Z" fill="#131c29" stroke={color} strokeWidth="2" strokeOpacity="0.72" />
          <path d="M96 192 L120 228 L144 192" fill="#0b1018" stroke="#475569" strokeWidth="2" />
          <rect x="44" y="204" width="34" height="9" rx="3" fill={color} fillOpacity="0.65" />
          <rect x="162" y="204" width="34" height="9" rx="3" fill={color} fillOpacity="0.65" />
          <rect x="148" y="236" width="16" height="26" rx="3" fill="#0f172a" stroke={color} strokeOpacity="0.6" strokeWidth="1.2" />
          {/* Neck */}
          <rect x="100" y="152" width="40" height="46" rx="8" fill="#b77e5a" />
          {/* Ears & Head */}
          <ellipse cx="76" cy="118" rx="8" ry="14" fill="#a86f4c" />
          <ellipse cx="164" cy="118" rx="8" ry="14" fill="#a86f4c" />
          <rect x="78" y="60" width="84" height="106" rx="36" fill="#c18864" stroke="#7d5036" strokeWidth="1.5" />
          {/* Salt-and-pepper hair */}
          <path d="M78 100 C74 50 96 42 120 42 C146 42 166 50 162 100 C152 72 90 72 78 100 Z" fill="#333c48" />
          {/* Stern brows & eyes */}
          <path d="M91 103 L112 107 M149 103 L128 107" stroke="#1f252e" strokeWidth="4.2" strokeLinecap="round" />
          <ellipse cx="102" cy="116" rx="5.5" ry="3.2" fill="#111" />
          <ellipse cx="138" cy="116" rx="5.5" ry="3.2" fill="#111" />
          <path d="M120 114 L115 134 L125 136" fill="none" stroke="#825338" strokeWidth="2.4" strokeLinecap="round" />
          {/* Thick moustache */}
          <path d="M96 142 Q120 132 144 142 Q132 150 120 144 Q108 150 96 142 Z" fill="#374151" />
          <path d="M108 154 L132 154" stroke="#754132" strokeWidth="2.5" strokeLinecap="round" />
          <path d="M79 112 Q80 154 106 168" fill="none" stroke={color} strokeWidth="2.5" strokeOpacity="0.85" />
        </g>
      )}

      {id === "nikhil" && (
        <g>
          {/* Tech hoodie & jacket */}
          <path d="M24 300 C30 226 68 192 120 192 C172 192 210 226 216 300 Z" fill="#1e2726" stroke={color} strokeWidth="2" strokeOpacity="0.7" />
          <path d="M84 192 L120 265 L156 192" fill="#111827" stroke="#334155" strokeWidth="2" />
          <path d="M102 196 L102 246 M138 196 L138 246" stroke={color} strokeOpacity="0.45" strokeWidth="1.5" />
          {/* Neck */}
          <rect x="104" y="156" width="32" height="44" rx="10" fill="#c78e67" />
          {/* Face */}
          <ellipse cx="120" cy="116" rx="40" ry="48" fill="#d19972" stroke="#88583c" strokeWidth="1.5" />
          {/* Messy dark hair */}
          <path d="M74 106 C70 52 96 36 124 40 C156 42 170 66 166 106 C158 84 146 72 124 76 C108 70 86 80 74 106 Z" fill="#0f141c" />
          {/* Modern thin glasses */}
          <g fill={color} fillOpacity="0.16" stroke="#dbeafe" strokeWidth="2.3">
            <rect x="88" y="106" width="26" height="17" rx="4" />
            <rect x="126" y="106" width="26" height="17" rx="4" />
            <line x1="114" y1="114" x2="126" y2="114" />
          </g>
          <circle cx="101" cy="114" r="3" fill="#0b1018" />
          <circle cx="139" cy="114" r="3" fill="#0b1018" />
          {/* Smirk & light stubble */}
          <path d="M120 118 L116 134 L124 136" fill="none" stroke="#915d40" strokeWidth="2" />
          <path d="M105 147 Q122 153 137 143" fill="none" stroke="#5b3428" strokeWidth="2.6" strokeLinecap="round" />
          <path d="M160 110 Q158 148 134 162" fill="none" stroke={color} strokeWidth="2.5" strokeOpacity="0.85" />
        </g>
      )}

      {id === "vikramaditya" && (
        <g>
          {/* Tailored suit */}
          <path d="M18 300 C24 222 66 190 120 190 C174 190 216 222 222 300 Z" fill="#161b24" stroke={color} strokeWidth="2" strokeOpacity="0.7" />
          <path d="M92 192 L120 264 L148 192 Z" fill="#090c12" />
          <path d="M84 192 L114 276 M156 192 L126 276" stroke={color} strokeOpacity="0.45" strokeWidth="2" />
          <circle cx="152" cy="236" r="4" fill={color} />
          {/* Neck */}
          <rect x="102" y="154" width="36" height="44" rx="10" fill="#ba835f" />
          {/* Face */}
          <ellipse cx="120" cy="114" rx="40" ry="50" fill="#c7916d" stroke="#7c5238" strokeWidth="1.5" />
          {/* Groomed silver-temple hair */}
          <path d="M78 104 C76 54 98 40 120 40 C142 40 164 54 162 104 C154 74 88 74 78 104 Z" fill="#1e2430" />
          <path d="M79 92 L83 114 M161 92 L157 114" stroke="#94a3b8" strokeWidth="3.5" strokeLinecap="round" />
          {/* Calm analytical eyes */}
          <path d="M92 103 L112 103 M128 103 L148 103" stroke="#181c24" strokeWidth="3" strokeLinecap="round" />
          <ellipse cx="102" cy="112" rx="5" ry="2.8" fill="#111" />
          <ellipse cx="138" cy="112" rx="5" ry="2.8" fill="#111" />
          {/* Neat beard */}
          <path d="M83 128 C85 156 102 166 120 166 C138 166 155 156 157 128 C148 148 134 152 120 152 C106 152 92 148 83 128 Z" fill="#232933" />
          <path d="M108 146 L132 146" stroke="#855246" strokeWidth="2.4" strokeLinecap="round" />
          <path d="M80 110 Q78 150 106 164" fill="none" stroke={color} strokeWidth="2.5" strokeOpacity="0.85" />
        </g>
      )}

      {id === "ananya" && (
        <g>
          {/* Crisp lab coat */}
          <path d="M22 300 C28 224 68 192 120 192 C172 192 212 224 218 300 Z" fill="#dbe6f2" stroke={color} strokeWidth="2" strokeOpacity="0.72" />
          <path d="M92 192 L120 264 L148 192 Z" fill="#132238" />
          <path d="M92 192 L112 260 M148 192 L128 260" stroke="#94a3b8" strokeWidth="2" />
          {/* Neck */}
          <rect x="105" y="156" width="30" height="44" rx="10" fill="#cf9673" />
          {/* Low bun hair */}
          <circle cx="152" cy="144" r="18" fill="#11161f" />
          <ellipse cx="120" cy="112" rx="44" ry="54" fill="#10151d" />
          {/* Face */}
          <ellipse cx="120" cy="116" rx="38" ry="47" fill="#d7a07b" stroke="#8c5a3e" strokeWidth="1.4" />
          {/* Side part */}
          <path d="M82 100 C86 64 114 54 148 64 C162 70 158 96 154 108 C144 82 114 78 82 100 Z" fill="#11161f" />
          {/* Lab glasses with cyan screen glint */}
          <g fill={color} fillOpacity="0.24" stroke="#0f172a" strokeWidth="2.4">
            <rect x="89" y="106" width="25" height="16" rx="4" />
            <rect x="126" y="106" width="25" height="16" rx="4" />
            <line x1="114" y1="114" x2="126" y2="114" />
          </g>
          <path d="M92 118 L108 108 M129 118 L145 108" stroke="#ffffff" strokeOpacity="0.55" strokeWidth="1.5" />
          <circle cx="101" cy="114" r="2.8" fill="#0c1017" />
          <circle cx="139" cy="114" r="2.8" fill="#0c1017" />
          <path d="M108 145 Q120 148 132 144" fill="none" stroke="#8b4244" strokeWidth="2.6" strokeLinecap="round" />
          <path d="M82 112 Q82 150 106 164" fill="none" stroke={color} strokeWidth="2.5" strokeOpacity="0.88" />
        </g>
      )}

      {!["rhea", "devraj", "nikhil", "vikramaditya", "ananya"].includes(id) && (
        <g>
          <circle cx="120" cy="108" r="38" fill={color} fillOpacity="0.32" stroke={color} strokeWidth="2" />
          <path d="M48 286 C52 210 80 176 120 176 C160 176 188 210 192 286 Z" fill={color} fillOpacity="0.22" stroke={color} strokeWidth="2" />
        </g>
      )}

      {/* Cinematic lower fade */}
      <rect x="0" y="210" width="240" height="90" fill={`url(#${gradId})`} fillOpacity="0.55" />
    </svg>
  );
}
