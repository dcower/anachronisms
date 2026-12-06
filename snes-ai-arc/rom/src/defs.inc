; ============================================================================
; Shared WRAM, Telemetry, UI & Button Definitions (SUPER FX2 // ARC SOLVER)
; ============================================================================

; ---- Scratch DP ($00..$0F) ----
!TMP0           = $00
!TMP1           = $02
!TMP2           = $04
!TMP3           = $06
!TMP4           = $08
!TMP5           = $0A
!TMP6           = $0C
!TMP7           = $0E

; ---- Telemetry Block ($0010..$003F — audited by verify_rom.py!) ----
!TEL_VBLANKS    = $10    ; total 60Hz VBlanks elapsed
!TEL_PUZ_IDX    = $12    ; active puzzle index (0..11)
!TEL_SEED       = $14    ; active uint16 LFSR seed
!TEL_STATE      = $16    ; 0=SEARCHING, 1=READY, 2=EDITING, 3=STEPPING
!TEL_TRIES_RUN  = $18    ; number of candidate tries executed (1..12)
!TEL_BEST_SCORE = $1A    ; best total score (0..72)
!TEL_BEST_EX1   = $1C    ; best Ex1 score (0..36)
!TEL_BEST_EX2   = $1E    ; best Ex2 score (0..36)
!TEL_BEST_TRY   = $20    ; 0-based try index that achieved best_score
!TEL_BEST_LEN   = $22    ; best prog_len (2..5)
!TEL_SOLVED     = $24    ; 1 if best_score == 72 else 0
!TEL_SEARCH_VBL = $26    ; pure GSU VBlanks for ENCODE + TRY_ONE(s)
!TEL_CUSTOM     = $28    ; 1 if user edited a grid, else 0
!TEL_STEP_IDX   = $2A    ; Step Mode prefix length (1..best_ops)
!TEL_END_RNG    = $2C    ; final LFSR state after last try
!TEL_SOLVE_CNT  = $2E    ; monotonic count of completed solves

; ---- Joypad & Request Latch ($0030..$004F) ----
!NMI_FLAG       = $30    ; set to 1 by 60Hz NMI
!JOY_CUR        = $32    ; current 16-bit joypad
!JOY_PREV       = $34    ; previous 16-bit joypad
!JOY_NEW        = $36    ; newly pressed buttons (edge-triggered)
!JOY_LATCH      = $38    ; OR-accumulated button presses consumed by main loop
!CUR_TRY        = $3A    ; current try index during search (0..11)
!CUR_EX1        = $3C    ; current try Ex1 score
!CUR_EX2        = $3E    ; current try Ex2 score
!CUR_PROGLEN    = $40    ; current try prog_len
!SHOW_LIVE_TRY  = $42    ; 1 while displaying live in-progress try, 0 = best
!PREV_VBL       = $44    ; VBlank snapshot for timing
!EDIT_GRID      = $46    ; 0=EX1_IN, 1=EX1_OUT, 2=EX2_IN, 3=EX2_OUT, 4=TEST_IN
!EDIT_X         = $48    ; cursor x (0..5)
!EDIT_Y         = $4A    ; cursor y (0..5)
!ANIM_TICK      = $4C    ; animation frame counter
!HIST_SHOW_LEN  = $4E    ; number of entries recorded in TRY_HIST (0..12)

; ---- Render Scratch DP ($0050..$007F) ----
!R_ROW          = $50
!R_COL          = $52
!R_PAL          = $54    ; tilemap palette bits (pal << 10)
!R_PTR          = $56
!R_TMP0         = $58
!R_TMP1         = $5A
!R_TMP2         = $5C
!R_GRID_SRC     = $5E    ; Cart SRAM offset of 36 B grid
!R_GRID_ROW     = $60    ; top-left tile row
!R_GRID_COL     = $62    ; top-left tile col
!R_NUM_VAL      = $64
!R_OP_IDX       = $66
!R_OP_CNT       = $68
!R_PROG_PTR     = $6A    ; Cart SRAM offset of prog bytes
!R_PROG_LEN     = $6C
!R_HL_STEP      = $6E    ; highlighted step index ($FFFF = none)

; ---- WRAM Buffers ($7E:0400..$7E:3FFF) ----
!OAM_LO         = $0400  ; 512 B OAM low table
!OAM_HI         = $0600  ;  32 B OAM high table
!BG1_MAP_BUF    = $7E2000 ; 2048 B (32x32 BG1 tilemap)
!BG2_MAP_BUF    = $7E2800 ; 2048 B (32x32 BG2 tilemap)

; ---- SNES Joypad Bits ($4218) ----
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

; ---- Mode 1 Tile & Palette Constants (all BG2 tiles use PRI_HI=$2000 over BG1!) ----
!PRI_HI         = $2000
!PAL_WHITE      = $2400  ; BG Pal 1 + Priority High
!PAL_GOLD       = $2800  ; BG Pal 2 + Priority High
!PAL_GREEN      = $2C00  ; BG Pal 3 + Priority High
!PAL_CYAN       = $3000  ; BG Pal 4 + Priority High
!PAL_SLATE      = $3400  ; BG Pal 5 + Priority High
!PAL_CORAL      = $3800  ; BG Pal 6 + Priority High
!PAL_CELLS      = $3C00  ; BG Pal 7 + Priority High (glossy beveled 4-color ARC blocks!)

; ---- BG2 Chrome Tile IDs ($40..$7F) ----
!T_PANEL        = $40
!T_BTOP         = $49
!T_BBOT         = $4A
!T_BLEFT        = $43
!T_BRIGHT       = $44
!T_CTL          = $45
!T_CTR          = $46
!T_CBL          = $47
!T_CBR          = $48
!T_PASS         = $4B
!T_FAIL         = $4C
!T_BAR_EMPTY    = $4D
!T_BAR_FULL     = $4E
!T_RAIL         = $4F
!T_DIV_L        = $50
!T_DIV_M        = $51
!T_DIV_R        = $52
!T_ARROW        = $53
!T_CHEV         = $54
!T_LOGO         = $55
!T_SPARK        = $56
!T_KEY_A        = $57
!T_KEY_B        = $58
!T_KEY_X        = $59
!T_KEY_L        = $5A
!T_KEY_R        = $5B
!T_KEY_ST       = $5C
!T_KEY_Y        = $5D
!T_BAR_L        = $5E
!T_BAR_R        = $5F
!T_CELL0        = $60
!T_CELL_SCAN    = $64
!T_SWATCH_C     = $65
!T_HDR_BG       = $68
!T_DOT_CYAN     = $6D
!T_DOT_GOLD     = $6E
!T_DOT_CORAL    = $6F
!T_DOT_GREEN    = $70

; ---- Search Constants ----
!N_TRIES        = 12
!N_PUZZLES      = 12

; ---- Shared Cart SRAM Buffer Offsets ($70:0100..$70:02FF) ----
!PUZ_EX1_IN     = $0100
!PUZ_EX1_OUT    = $0124
!PUZ_EX2_IN     = $0148
!PUZ_EX2_OUT    = $016C
!PUZ_TEST_IN    = $0190
!PUZ_NAME       = $01B4
!PUZ_SEED_MEM   = $01BE
!CUR1_GRID      = $01C0
!CUR2_GRID      = $01E4
!TMP_GRID       = $0208
!VM_IN_GRID     = $022C
!VM_OUT_GRID    = $0250
!TRY_PROG       = $0280
!VM_PROG        = $0288
!BEST_PROG      = $0290
!TRY_HIST       = $02A0
