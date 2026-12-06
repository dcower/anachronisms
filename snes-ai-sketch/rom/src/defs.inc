; ============================================================================
; Shared WRAM & Constant Definitions for SUPERFX SKETCH CODER (Mode 1 + GSU-2)
; ============================================================================

; ---- WRAM Direct Page Variables ($00:0000..$00:00FF) ----
!TMP0           = $00
!TMP1           = $02
!TMP2           = $04
!TMP3           = $06
!TMP4           = $08
!TMP5           = $0A

; Telemetry Block ($0010..$004F — audited by verify_rom.py!)
!TEL_VBLANKS    = $10    ; uint16 total 60Hz VBlanks elapsed
!TEL_PRESET     = $12    ; uint16 active preset index (0..11, or $FFFF = CUSTOM)
!TEL_STATE      = $14    ; uint16 0=EDIT/IDLE, 1=AI_CODING, 2=AI_DONE, 3=REPLAY
!TEL_DIFF_MODE  = $16    ; uint16 0=Clean AI canvas, 1=Residual Diff Overlay
!TEL_CUR_X      = $18    ; uint16 cursor X (0..15)
!TEL_CUR_Y      = $1A    ; uint16 cursor Y (0..15)
!TEL_STEPS      = $1C    ; uint16 synthesized program step count (0..8)
!TEL_VIEW_STEP  = $1E    ; uint16 active/highlighted step during coding/replay (0..8)
!TEL_IOU_PCT    = $20    ; uint16 current IoU % (0..100)
!TEL_INTER      = $22    ; uint16 current intersection pixels (0..256)
!TEL_UNION      = $24    ; uint16 current union pixels (0..256)
!TEL_AI_VBL     = $26    ; uint16 exact VBlanks taken by SuperFX synthesis
!TEL_RUNS       = $28    ; uint16 total syntheses completed
!TEL_CUSTOM     = $2A    ; uint16 1 if user edited canvas with D-pad/B/Y/SEL

; Input & Request Flags ($0030..$004F)
!JOY_CUR        = $30    ; current 16-bit SNES joypad state
!JOY_PREV       = $32    ; previous 16-bit SNES joypad state
!JOY_NEW        = $34    ; newly pressed buttons (edge-triggered, consumed by main loop)
!NMI_FLAG       = $36    ; set by 60Hz NMI
!PREV_VBL       = $38    ; VBlank snapshot for timing
!DIRTY_LEFT     = $3A    ; 1 = re-plot & DMA Left canvas (Sketchpad)
!DIRTY_RIGHT    = $3C    ; 1 = re-plot & DMA Right canvas (AI Output)
!DIRTY_HUD      = $3E    ; 1 = rebuild & DMA BG2 HUD tilemap
!DPAD_REP_TMR   = $40    ; auto-repeat timer for holding D-pad
!REPLAY_TMR     = $42    ; frame countdown between replay strokes
!FLASH_DIFF_TMR = $44    ; brief residual diff flash countdown during live coding
!CUSTOM_EDITED  = $46    ; scratch flag
!JOY_LATCH      = $48    ; OR-accumulated button edges from NMI so taps are NEVER dropped!

; Render scratch in DP ($50..$7F)
!OAM_IDX        = $50
!OAM_X          = $52
!OAM_Y          = $54
!OAM_TILE       = $56
!OAM_ATTR       = $58
!OAM_BIG        = $5A
!R_ROW          = $5C
!R_COL          = $5E
!R_PAL          = $60
!R_PTR          = $62
!R_TMP0         = $64
!R_TMP1         = $66
!R_TMP2         = $68
!R_TMP3         = $6A
!R_PANEL_OFF    = $6C    ; $0000 for transparent ASCII, $0040 for dark-panel-backed ASCII
!R_STEP_IDX     = $6E

; ---- WRAM Shadow Buffers ($7E:0400..$7E:2FFF) ----
!OAM_LO         = $0400  ; 512 B OAM low table
!OAM_HI         = $0600  ;  32 B OAM high table
!HUD_MAP        = $7E2000 ; 2,048 B BG2 32x32 tilemap
!BG1_MAP        = $7E2800 ; 2,048 B BG1 32x32 tilemap

; ---- BG2 Mode 1 Tilemap Palette + Priority Words (Priority 1 = $2000 | pal<<10) ----
!HUD_WHITE      = $2400  ; BG Pal 1: Crisp White + Multi-color SNES Keycaps + Chrome
!HUD_GOLD       = $2800  ; BG Pal 2: Warm SuperFX Gold
!HUD_GREEN      = $2C00  ; BG Pal 3: Glowing Emerald Green
!HUD_CYAN       = $3000  ; BG Pal 4: Electric Cyan
!HUD_SLATE      = $3400  ; BG Pal 5: Cool Steel Slate
!HUD_RED        = $3800  ; BG Pal 6: Vibrant Coral Red
!HUD_HILITE     = $3C00  ; BG Pal 7: Highlighted Active Bytecode Row

!FLIP_H         = $4000
!FLIP_V         = $8000
!FLIP_HV        = $C000

; ---- BG2 Chrome Tile Indices (gen_hud.py, 256 tiles = 8,192 B at VRAM $4000) ----
!T_PANEL        = $0080  ; Solid dark recessed panel fill
!T_HDR_STRIP    = $0081  ; Elevated top header strip
!T_HAIRLINE     = $0082  ; Subtle horizontal hairline
!T_VSEP         = $0083  ; Subtle vertical separator
!T_HDR_BOT      = $0084  ; Header bottom bevel accent
!T_SLOT_DARK    = $0085  ; Deep dark recessed slot

!T_BZ_TOP       = $0088  ; Canvas beveled top rail (V-flip -> bottom)
!T_BZ_TRIM      = $0089  ; Canvas beveled gold pinstripe center trim
!T_BZ_LEFT      = $008A  ; Canvas beveled left rail (H-flip -> right)
!T_BZ_RIVET     = $008B  ; Canvas beveled left rivet grip (H-flip -> right)
!T_BZ_CORNER    = $008C  ; Canvas gold corner clasp (H->TR, V->BL, HV->BR)
!T_BZ_CEXT_H    = $008D  ; Canvas corner horizontal ext
!T_BZ_CEXT_V    = $008E  ; Canvas corner vertical ext

!T_TERM_TL      = $0090  ; Terminal rounded metallic corner
!T_TERM_H       = $0091  ; Terminal horizontal border
!T_TERM_V       = $0092  ; Terminal vertical border
!T_TERM_DIV     = $0093  ; Terminal center column divider
!T_TERM_T       = $0094  ; Terminal top/bottom T-junction

!T_GAUGE_L0     = $0098  ; LED gauge left cap empty (H-flip -> right empty)
!T_GAUGE_L1     = $0099  ; LED gauge left cap filled (H-flip -> right filled)
!T_GAUGE_M0     = $009A  ; LED gauge mid slot empty
!T_GAUGE_M1     = $009B  ; LED gauge mid slot filled
!T_GAUGE_MH     = $009C  ; LED gauge mid slot half-filled
!T_GAUGE_TIP    = $009D  ; LED gauge glowing active tip

!T_EMB_STYLUS   = $00A0  ; SuperFX stylus emblem
!T_EMB_CHIP     = $00A1  ; SuperFX AI neural chip emblem
!T_PILL_GOLD    = $00A2  ; Gold pill left cap (H-flip -> right)
!T_PILL_SLATE   = $00A3  ; Slate pill left cap (H-flip -> right)
!T_FLOW_ON      = $00A4  ; Glowing >> flow arrow
!T_FLOW_OFF     = $00A5  ; Dim >> flow arrow
!T_CHEVRON      = $00A6  ; Active step > chevron on panel
!T_DOT          = $00A7  ; Glowing status/legend dot
!T_VSTEP_0      = $00A8  ; Vertical step LED empty
!T_VSTEP_1      = $00A9  ; Vertical step LED lit
!T_CHECK        = $00AA  ; Checkmark done glyph

!T_BTN_A        = $00B0  ; Crimson (A) keycap
!T_BTN_B        = $00B1  ; Gold (B) keycap
!T_BTN_Y        = $00B2  ; Emerald (Y) keycap
!T_BTN_X        = $00B3  ; Cobalt (X) keycap
!T_BTN_L        = $00B4  ; Silver (L) keycap
!T_BTN_R        = $00B5  ; Silver (R) keycap
!T_BTN_ST_L     = $00B6  ; Silver (ST left
!T_BTN_ST_R     = $00B7  ; Silver T) right
!T_BTN_SL_L     = $00B8  ; Silver (SL left
!T_BTN_SL_R     = $00B9  ; Silver L) right
!T_BTN_DPAD     = $00BA  ; Classic SNES (+) D-pad glyph

; ---- SNES Joypad Bitmasks ($4218) ----
!BTN_R          = $0010
!BTN_L          = $0020
!BTN_X          = $0040
!BTN_A          = $0080
!BTN_RIGHT      = $0100
!BTN_LEFT       = $0200
!BTN_DOWN       = $0400
!BTN_UP         = $0800
!BTN_START      = $1000
!BTN_SELECT     = $2000
!BTN_Y          = $4000
!BTN_B          = $8000
!BTN_DPAD       = $0F00

; ---- Cart SRAM Shared Mailbox & Buffers ($70:0000..$70:77FF, RAMBR = $00) ----
!SRAM_CMD       = $700000 ; uint16: 0=INIT, 1=STEP, 2=REPLAY_UPTO, 3=PLOT_CANVAS
!SRAM_ARG0      = $700002 ; uint16: replay step count / canvas sel (0=Left, 1=RightClean, 2=RightDiff)
!SRAM_STEP      = $700004 ; uint16: completed steps (0..8)
!SRAM_DONE      = $700006 ; uint16: 1 if HALT or max steps reached
!SRAM_INTER     = $700008 ; uint16: intersection pixels (0..256)
!SRAM_UNION     = $70000A ; uint16: union pixels (0..256)
!SRAM_IOU_PCT   = $70000C ; uint16: floor(inter*100 / union) (0..100)
!SRAM_PROG_LEN  = $70000E ; uint16: emitted instructions count (0..8)
!SRAM_LAST_GAIN = $700010 ; int16:  last step IoU gain indicator (1=improved, 0=kept/halt)
!SRAM_CAND_USED = $700012 ; uint16: which candidate won (0=greedy, 1..K=fallback)

!SRAM_PROG_BUF  = $700100 ; 32 B: 8 x 4-byte instructions (OP, X, Y, PARAM)
!SRAM_TARGET    = $700200 ; 256 B: 16x16 user sketchpad binary grid (0 or 1)
!SRAM_RENDERED  = $700300 ; 256 B: 16x16 AI reconstructed binary grid (0 or 1)
!SRAM_CAND_BUF  = $700400 ; 256 B: 16x16 scratch candidate canvas for on-chip IoU verifier
!SRAM_STEP_IOUS = $700500 ; 16 B: 8 x uint16 IoU % after each step 0..7

; Hardware 4bpp PLOT Canvas Buffers in Cart SRAM (SCMR=$19 4bpp 128px column-major!)
; Each 96x96 canvas uses 12 columns x 512 B/col = 6,144 B (rows 0..11 = 384 B/col DMA'd!)
!SRAM_FB_LEFT   = $704000 ; SCBR=$10 ($4000..$57FF): Left 96x96 Sketchpad 4bpp tiles
!SRAM_FB_RIGHT  = $706000 ; SCBR=$18 ($6000..$77FF): Right 96x96 AI Canvas 4bpp tiles
