// Palette and team styling. Team identity is carried by colour AND fill style
// (first team solid, second team hollow), so it survives colour-blindness and greyscale.

export const THEME = {
  bg: '#0b0e12',
  floor: [33, 40, 48],
  grid: 'rgba(255,255,255,0.04)',
  wallTop: '#414c5a',
  wallRim: '#8696aa',
  wallFace: '#262e38',
  fog: 'rgba(4,6,9,0.6)',
  fogHatch: 'rgba(255,255,255,0.05)',
  fogEdge: 'rgba(255,255,255,0.16)',
  text: '#dfe5ec',
  dim: '#8a95a3',
  hpHigh: '#6fd088',
  hpMid: '#e2c353',
  hpLow: '#ee6a5c',
  shield: '#bfe6ff',
  stun: '#ffe36e',
  slow: '#7fd6ff',
  warn: '#ffb454',
  bad: '#ee6a5c',
  ok: '#6fd088',
  you: '#ffffff',
  changed: '#ff6fd8',
  fieldDamage: '236,106,94',
  fieldSlow: '127,214,255',
  font: '"Segoe UI", system-ui, -apple-system, sans-serif',
  mono: '"Cascadia Mono", Consolas, "SF Mono", monospace',
};

const TEAM_STYLES = [
  { color: '#f3a53c', rgb: '243,165,60', ink: '#1a1206', solid: true },
  { color: '#52bdf7', rgb: '82,189,247', ink: '#0d1820', solid: false },
  { color: '#c792f5', rgb: '199,146,245', ink: '#170f20', solid: true },
  { color: '#8fd65a', rgb: '143,214,90', ink: '#0f1a08', solid: false },
];
const NEUTRAL = { color: '#9aa6b4', rgb: '154,166,180', ink: '#101418', solid: false };

export function teamStyle(index) {
  return index >= 0 ? TEAM_STYLES[index % TEAM_STYLES.length] : NEUTRAL;
}

export function hpColor(frac) {
  if (frac > 0.5) return THEME.hpHigh;
  if (frac > 0.25) return THEME.hpMid;
  return THEME.hpLow;
}
