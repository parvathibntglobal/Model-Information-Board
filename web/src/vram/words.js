/**
 * THE VRAM TOOL'S WORDS (moved here 2026-11-30 so the Models hub's "can I run
 * it" panel says exactly what the calculator says). Words only: every number
 * comes from GET /local-models (vram/estimate.js).
 */
export const QUANT_WORDS = { Q4_K_M: '4-bit', Q8_0: '8-bit' }
export const CACHE_WORDS = { f16: 'Standard (16-bit)', q8_0: '8-bit (smaller)' }
export const GROUPS = [
  ['fits', 'Fits', 'Room to spare after the file, the context and the runtime.'],
  ['tight', 'Tight', 'Fits, with little or no room left. Close other GPU apps, or pick a shorter context.'],
  ['unknown', "Can't tell", "The file and the runtime fit, but the context's memory is either unknown for this model, or known only as an upper bound that does not fit - so it may or may not. Never counted as nothing."],
  ['wont', "Won't fit", 'Needs more memory than this hardware has. Most can still run partly on the CPU, much more slowly.'],
]
