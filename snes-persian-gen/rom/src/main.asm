; ============================================================================
; SUPER FX2 // PERSIAN CAT GENERATOR (1993 SNES + GSU-2 @ 21.47 MHz)
; ============================================================================
; Main CPU: Ricoh 5A22 (65C816 @ 3.58 MHz)
; Coprocessor: SuperFX GSU-2 @ 21.47 MHz (src/gsu_catgan.asm)
; Display: Mode 3 (BG1 = 8bpp 128x128 2x-scaled 64x64 cat framebuffer,
;                  BG2 = 4bpp crisp HUD with coat selector, seed & progress!)
; Controls:
;   A           : Generate brand-new Persian cat (seed + 1)
;   L / R / SEL : Cycle coat class (ANY, WHITE, GINGER, SILVER, BLACK, CALICO)
;   Left / Right: Step seed -1 / +1
;   Up / Down   : Step seed +16 / -16
;   Start       : Toggle AUTO gallery mode
; ============================================================================

lorom

; ---- WRAM Direct Page Variables ($00:0000..$00:00FF -> $7E:0000..$7E:00FF) ----
!TMP0        = $00
!TMP1        = $02
!TMP2        = $04
!TMP3        = $06
!NMI_FLAG    = $08
!JOY_CUR     = $0A
!JOY_PREV    = $0C
!JOY_NEW     = $0E

; Telemetry block ($0010..$0035 — matches snes_runner WRAM readout!)
!TEL_VBLANKS = $10      ; total 60Hz VBlanks elapsed
!TEL_CATS    = $12      ; total complete Persian cats generated
!TEL_LASTVBL = $14      ; exact VBlanks taken by last full cat!
!TEL_SEED    = $16      ; active uint16 seed (starts at 0!)
!TEL_COAT    = $18      ; active coat class (0..5: ANY,WHITE,GINGER,SILVER,BLACK,CALICO)
!TEL_STRIP   = $1A      ; current strip completed (0..8)
!TEL_STATE   = $1C      ; 0 = global, 1 = streaming strips, 2 = ready/idle
!TEL_SEC10   = $1E      ; last generation time in tenths of a second (e.g. 64 = 6.4s)

!START_VBL   = $20      ; VBlank count at start of current cat
!AUTO_MODE   = $22      ; 0 = manual hold, 1 = auto-gallery
!AUTO_WAIT   = $24      ; VBlank countdown before next auto cat
!RESTART_REQ = $26      ; 1 = user changed seed/coat, restart immediately!
!CUR_STRIP   = $28      ; strip loop index 0..7
!DMA_COL     = $2A      ; column loop index 0..15 for strip DMA
!DMA_SRC     = $2C      ; SRAM source offset for strip DMA
!DMA_DST     = $2E      ; VRAM word dest for strip DMA
!AUTO_EXPORT = $30      ; mirrors AUTO_MODE at snes_runner's $30 slot!
!PEND_SEED   = $32      ; 60Hz NMI-accumulated target seed (zero lost taps!)
!PEND_COAT   = $34      ; 60Hz NMI-accumulated target coat (0..5)
!AUTO_DIRTY  = $36      ; 1 = START toggled AUTO_MODE, redraw status row
!HUD_ROW_BUF = $0380    ; 64-byte (32-tile) staging buffer in WRAM for BG2 HUD DMA

; ---- SNES SuperFX LoROM Header ($00:FFB0..$00:FFFF) ----
org $00FFB0
    db "01"                  ; Maker code
    db "PCFX"                ; Game code
    db 0,0,0,0,0,0           ; Reserved
    db $00                   ; Expansion Flash size (none)
    db $06                   ; Expansion RAM size: 64 KB ($70:0000-$70:FFFF)
    db $00, $00              ; Special version, chipset subtype

org $00FFC0
    db "SUPERFX PERSIAN CATS " ; 21-byte SNES ROM header title
    db $20                   ; Slow LoROM
    db $15                   ; SuperFX + RAM + Battery
    db $09                   ; ROM size: 512 KB (patched by build.py if larger)
    db $00                   ; Standard RAM size (0; SuperFX uses $FFBD)
    db $01                   ; USA / NTSC 60 Hz
    db $33                   ; Extended header valid
    db $00                   ; Version 1.0
    dw $0000, $FFFF          ; Checksum complement & checksum (patched by build.py)

org $00FFE4
    dw EmptyIrq, EmptyIrq, EmptyIrq, NmiHandler, EmptyIrq, EmptyIrq
org $00FFF4
    dw EmptyIrq, EmptyIrq, EmptyIrq, EmptyIrq, Reset, EmptyIrq

; ============================================================================
; Bank $00: 65C816 Main Program ($00:8000..$00:FFFF)
; ============================================================================
org $008000
arch 65816

EmptyIrq:
    rti

NmiHandler:
    jmp WramNmiDest          ; Share identical 60Hz NMI + joypad latch in WRAM!

Reset:
    sei
    clc
    xce                      ; Native 65816 mode
    rep #$38                 ; 16-bit A/X/Y, decimal off
    ldx #$1FFF
    txs
    lda #$0000
    tcd                      ; Direct Page = $0000
    sep #$20
    lda #$00
    pha
    plb                      ; Data Bank = $00

    ; Forced blank & disable interrupts/DMA
    lda #$80
    sta $2100
    stz $4200
    stz $420B
    stz $420C
    stz $212E : stz $212F
    stz $2130 : stz $2131

    ; Clear DP ($0000..$00FF)
    ldx #$0000
.clr_dp:
    stz $00,x
    inx
    cpx #$0100
    bne .clr_dp

    ; Install SuperFX RON=1 WRAM NMI trampoline at $00:0108
    lda #$4C
    sta $0108
    rep #$20
    lda #WramNmiDest
    sta $0109
    sep #$20

    ; Copy relocatable WRAM GSU runner & NMI handler to $0200
    ldx #$0000
.copy_wram:
    lda WramCodeSrc,x
    sta $0200,x
    inx
    cpx.w #(WramCodeEnd-WramCodeSrc)
    bne .copy_wram

    ; Ensure GSU is stopped and SNES owns ROM+RAM (SCMR=$03)
    lda #$03
    sta $303A
    lda #$A0                 ; CFGR: IRQ mask=1, MS0=1 (fast multiplier!)
    sta $3037
    lda #$01                 ; CLSR: 21.47 MHz high-speed mode!
    sta $3038
    lda #$01                 ; SCBR: $01 -> 128x128 FB at $70:0400
    sta $3039

    ; ---- Configure PPU Mode 3 (BG1 8bpp 128x128 Cat + BG2 4bpp HUD) ----
    lda #$03                 ; Mode 3, 8x8 tiles
    sta $2105
    lda #$70                 ; BG1 tilemap at VRAM word $7000 (32x32)
    sta $2107
    lda #$74                 ; BG2 tilemap at VRAM word $7400 (32x32)
    sta $2108
    lda #$60                 ; BG1 chr=$0000, BG2 chr=$6000
    sta $210B
    lda #$03                 ; Enable BG1 + BG2 on main screen
    sta $212C
    stz $212D

    ; Scroll: HOFS=0, VOFS=-1 ($FFFF) so tile row r aligns to Y=r*8!
    stz $210D : stz $210D
    lda #$FF : sta $210E : sta $210E
    stz $210F : stz $210F
    lda #$FF : sta $2110 : sta $2110

    ; Clear all 64 KB of VRAM ($0000..$7FFF words)
    lda #$80
    sta $2115
    rep #$20
    stz $2116
    lda #$1809
    sta $4300
    lda #ZeroWord
    sta $4302
    stz $4305                ; 65536 bytes
    sep #$20
    lda #$00
    sta $4304
    lda #$01
    sta $420B

    ; Upload 256-color CGRAM palette (512 B) from GSU Linear Bank $41:$8000!
    sep #$20
    stz $2121
    rep #$20
    lda #$2200
    sta $4300
    lda #$8000
    sta $4302
    lda #512
    sta $4305
    sep #$20
    lda #$41
    sta $4304
    lda #$01
    sta $420B

    ; Upload BG2 4bpp HUD font + frame + progress tiles (4480 B = 140 tiles) -> VRAM $6000
    rep #$20
    lda #$6000
    sta $2116
    lda #$1801
    sta $4300
    lda #HudFontData
    sta $4302
    lda #4480
    sta $4305
    sep #$20
    lda #$00                 ; HudFontData is in Bank $00
    sta $4304
    lda #$01
    sta $420B

    ; Build BG1 tilemap at VRAM $7000:
    ;   Outside viewport: blank tile 256 ($0100)
    ;   Centered 16x16 viewport (cols 8..23, rows 6..21): column-major tile(tx, ty) = tx*16 + ty!
    rep #$20
    lda #$7000
    sta $2116
    ldx #$0400
    lda #$0100               ; Tile 256 (empty/backdrop)
.bg1_clr:
    sta $2118
    dex
    bne .bg1_clr

    ldy #$0000               ; ty = 0..15
.bg1_row:
    tya
    clc : adc #$0006         ; row = 6 + ty
    asl : asl : asl : asl : asl
    clc : adc #$0008         ; col = 8
    adc #$7000
    sta $2116
    ldx #$0000               ; tx = 0..15
.bg1_col:
    txa
    asl : asl : asl : asl    ; tx * 16
    sta !TMP0
    tya
    clc : adc !TMP0          ; tile = tx * 16 + ty (matches GSU-2 HT=00 128px PLOT!)
    sta $2118
    inx
    cpx #$0010
    bne .bg1_col
    iny
    cpy #$0010
    bne .bg1_row

    ; Clear BG2 tilemap ($7400..$77FF) to transparent space tile 0 with priority 1
    lda #$7400
    sta $2116
    ldx #$0400
    lda #$2000
.bg2_clr:
    sta $2118
    dex
    bne .bg2_clr

    ; Draw static HUD banner, centered 128x128 viewport frame, side specs, controls
    jsr DrawStaticHud

    ; Initialize state: seed = 1 (curated boot Persian cat!), coat = 0 (ANY), manual mode
    rep #$20
    lda #$0001
    sta !TEL_SEED
    sta !PEND_SEED
    stz !TEL_COAT
    stz !PEND_COAT
    stz !TEL_CATS
    stz !TEL_STRIP
    stz !TEL_STATE
    stz !TEL_SEC10
    stz !AUTO_MODE
    stz !AUTO_EXPORT
    stz !RESTART_REQ

    jsr BuildHeaderRow
    jsr DmaHeaderRow
    jsr BuildStatusRow
    jsr DmaStatusRow

    ; Enable NMI + Auto-Joypad Read ($4200 = $81) and turn screen ON immediately!
    sep #$20
    lda #$81
    sta $4200
    jsr WaitVBlank
    sep #$20
    lda #$0F
    sta $2100

; ============================================================================
; MAIN STREAMING PERSIAN CAT GENERATOR LOOP
; ============================================================================
StartNewCat:
    rep #$20
    sei
    lda !PEND_SEED
    sta !TEL_SEED
    lda !PEND_COAT
    sta !TEL_COAT
    stz !RESTART_REQ
    cli
    stz !TEL_STRIP
    stz !TEL_STATE           ; state 0 = global stage 0..2
    lda !TEL_VBLANKS
    sta !START_VBL

    ; Clear BG1 128x128 VRAM tiles to backdrop so new cat visibly streams down!
    ; (8 strips x 16 cols x 128B = 16KB; clear in 4 VBlanks? Actually only takes 3 frames!)
    jsr ClearCatViewportVram

    ; Update Header (Coat + Seed) & Status Row (progress bar empty)
    jsr BuildHeaderRow
    jsr WaitVBlank
    jsr DmaHeaderRow
    jsr BuildStatusRow
    jsr DmaStatusRow

    ; ---- PHASE 0: GSU-2 Global Stages (PRNG + Mapping + 4x4 -> 8x8 -> 16x16) ----
    rep #$20
    lda #$0000
    sta $700000              ; V_CMD = 0
    lda !TEL_SEED
    sta $700002              ; V_SEED
    lda !TEL_COAT
    sta $700004              ; V_COAT
    jsr RunGsuAndWait

    ; Check if user pressed a button during global phase!
    jsr PollJoypad
    rep #$20
    lda !RESTART_REQ
    bne StartNewCat

    ; ---- PHASE 1: Stream 8 Horizontal Strips (strip = 0..7) ----
    lda #$0001
    sta !TEL_STATE           ; state 1 = streaming strips
    stz !CUR_STRIP

.strip_loop:
    rep #$20
    lda #$0001
    sta $700000              ; V_CMD = 1
    lda !CUR_STRIP
    sta $700006              ; V_STRIP (0..7)
    jsr RunGsuAndWait

    ; Advance strip count & compute live elapsed tenths-of-second
    rep #$20
    lda !CUR_STRIP
    inc a
    sta !TEL_STRIP
    jsr ComputeElapsedSec10
    jsr BuildStatusRow

    ; Wait for VBlank, then DMA ONLY this strip's 16 cols x 128B = 2,048 B + Status HUD!
    ; Zero forced blank, zero flicker — cat materializes smoothly scanline-by-scanline!
    jsr WaitVBlank
    jsr DmaCurrentStrip
    jsr DmaStatusRow

    ; Poll joypad between strips so coat/seed switches feel instant!
    jsr PollJoypad
    rep #$20
    lda !RESTART_REQ
    beq .no_rst
    jmp StartNewCat
.no_rst:
    lda !CUR_STRIP
    inc a
    sta !CUR_STRIP
    cmp #$0008
    bcc .strip_loop

    ; ---- COMPLETE! Record exact VBlanks & increment cat counter ----
    rep #$20
    lda #$0002
    sta !TEL_STATE           ; state 2 = ready/complete
    lda !TEL_VBLANKS
    sec : sbc !START_VBL
    sta !TEL_LASTVBL
    inc !TEL_CATS
    jsr ComputeElapsedSec10
    jsr BuildStatusRow
    jsr WaitVBlank
    jsr DmaStatusRow

    ; Reset auto-gallery countdown (~180 VBlanks = 3.0 seconds)
    rep #$20
    lda.w #180
    sta !AUTO_WAIT

; ---- Idle / Gallery Wait Loop ----
IdleLoop:
    jsr WaitVBlank
    jsr PollJoypad
    rep #$20
    lda !RESTART_REQ
    beq .chk_auto
    jmp StartNewCat
.chk_auto:
    lda !AUTO_MODE
    beq IdleLoop
    lda !AUTO_WAIT
    dec a
    sta !AUTO_WAIT
    bne IdleLoop
    ; Auto-gallery: step seed + 1 and stream next Persian cat!
    sei
    inc !PEND_SEED
    cli
    jmp StartNewCat

; ============================================================================
; RunGsuAndWait: Launch SuperFX GSU-2 @ 21.47 MHz from WRAM trampoline!
; ============================================================================
RunGsuAndWait:
    sep #$20
    lda #$01
    sta $3039                ; SCBR = $01 ($70:0400)
    lda #$A0
    sta $3037                ; CFGR = $A0 (fast mult, IRQ masked)
    lda #$01
    sta $3038                ; CLSR = $01 (21.47 MHz)
    lda #$01
    sta $3034                ; PBR = $01 (GSU code bank)
    lda #$1B                 ; SCMR: RON=1, RAN=1, HT=00 (128px), MD=11 (8bpp)
    sta $303A
    jsr WramRunGsuDest
    rts

; ============================================================================
; ClearCatViewportVram: Clear 16 KB (256 tiles) of BG1 VRAM in 4 clean VBlanks
; ============================================================================
ClearCatViewportVram:
    rep #$20
    stz !TMP0                ; word offset 0, $0800, $1000, $1800
    lda #$0004
    sta !TMP1
.clr_chunk:
    jsr WaitVBlank
    sep #$20
    lda #$80
    sta $2115
    rep #$20
    lda !TMP0
    sta $2116
    lda #$1809               ; fixed source byte -> VRAM word
    sta $4300
    lda #ZeroWord
    sta $4302
    lda #$1000               ; 4,096 bytes per VBlank (well inside 5.5KB VBlank budget!)
    sta $4305
    sep #$20
    lda #$00
    sta $4304
    lda #$01
    sta $420B
    rep #$20
    lda !TMP0
    clc : adc #$0800         ; +2048 words = +4096 bytes
    sta !TMP0
    dec !TMP1
    bne .clr_chunk
    rts

; ============================================================================
; DmaCurrentStrip: DMA 16 columns x 128 B = 2,048 B for strip !CUR_STRIP
; Column c (0..15) of strip s (0..7) is at:
;   SRAM: $70:0400 + c*1024 + s*128
;   VRAM word: c*512 + s*64
; Total time: ~13 scanlines (fits cleanly in ONE 38-scanline VBlank!)
; ============================================================================
DmaCurrentStrip:
    sep #$20
    lda #$80
    sta $2115
    rep #$20
    lda !CUR_STRIP
    asl : asl : asl : asl : asl : asl ; s * 64 (VRAM word offset)
    sta !DMA_DST
    asl                               ; s * 128 (SRAM byte offset)
    clc : adc #$0400
    sta !DMA_SRC

    lda #$1801
    sta $4300
    sep #$20
    lda #$70
    sta $4304

    rep #$20
    ldx #$0010               ; 16 tile columns
.dma_col_lp:
    lda !DMA_DST
    sta $2116
    lda !DMA_SRC
    sta $4302
    lda #$0080               ; 128 bytes (2 tiles vertically = 16px tall!)
    sta $4305
    sep #$20
    lda #$01
    sta $420B
    rep #$20
    lda !DMA_DST
    clc : adc #$0200         ; +512 VRAM words (+1024 bytes)
    sta !DMA_DST
    lda !DMA_SRC
    clc : adc #$0400         ; +1024 SRAM bytes
    sta !DMA_SRC
    dex
    bne .dma_col_lp
    rts

; ============================================================================
; ComputeElapsedSec10: !TEL_SEC10 = (TEL_VBLANKS - START_VBL) / 6 (approx 0.1s!)
; ============================================================================
ComputeElapsedSec10:
    rep #$20
    lda !TEL_VBLANKS
    sec : sbc !START_VBL
    sta $4204
    sep #$20
    lda #6
    sta $4206
    nop : nop : nop : nop : nop : nop : nop : nop
    rep #$20
    lda $4214
    sta !TEL_SEC10
    rts

; ============================================================================
; PollJoypad:
;   $8000=B, $4000=Y, $2000=Select, $1000=Start,
;   $0800=Up, $0400=Down, $0200=Left, $0100=Right,
;   $0080=A, $0040=X, $0020=L, $0010=R
; ============================================================================
PollJoypad:
    rep #$20
    lda !AUTO_DIRTY
    beq .pj_done
    stz !AUTO_DIRTY
    jsr BuildStatusRow
    jsr WaitVBlank
    jsr DmaStatusRow
.pj_done:
    rts

WaitVBlank:
    rep #$20
    stz !NMI_FLAG
.wv_lp:
    wai
    lda !NMI_FLAG
    beq .wv_lp
    rts

; ============================================================================
; DrawStaticHud: Crisp Centered 128x128 Frame, Title Banner & Controls
; ============================================================================
DrawStaticHud:
    sep #$20
    lda #$80
    sta $2115
    rep #$20

    ; Row 2 ($7400 + 2*32 + 1 = $7441): Cat emblem + gold title + cat emblem
    lda #$7441
    sta $2116
    lda #$208B               ; tile 139: gold cat face emblem!
    sta $2118
    lda #$7443
    ldx #HudBannerStr : jsr WriteStaticStrGold
    lda #$745E
    sta $2116
    lda #$208B
    sta $2118

    ; Top frame rail at row 5, cols 7..24 ($7400 + 5*32 + 7 = $74A7)
    lda #$74A7
    sta $2116
    lda #$2084               ; top-left gold corner
    sta $2118
    ldx.w #16
    lda #$2080               ; top gray rail
.top_bar:
    sta $2118 : dex : bne .top_bar
    lda #$2085               ; top-right gold corner
    sta $2118

    ; Bottom frame rail at row 22, cols 7..24 ($7400 + 22*32 + 7 = $76C7)
    lda #$76C7
    sta $2116
    lda #$2086               ; bottom-left gold corner
    sta $2118
    ldx.w #16
    lda #$2081               ; bottom gray rail
.bot_bar:
    sta $2118 : dex : bne .bot_bar
    lda #$2087               ; bottom-right gold corner
    sta $2118

    ; Side rails at rows 6..21, cols 7 and 24
    ldy.w #6
.side_lp:
    tya : asl : asl : asl : asl : asl
    clc : adc #$7407
    sta $2116
    lda #$2082
    sta $2118
    tya : asl : asl : asl : asl : asl
    clc : adc #$7418
    sta $2116
    lda #$2083
    sta $2118
    iny : cpy.w #22 : bne .side_lp

    ; Subtle left margin hardware badges (cols 2..5)
    lda #$7522 : ldx #HudL0 : jsr WriteStaticStrGold
    lda #$7562 : ldx #HudL1 : jsr WriteStaticStrWhite
    lda #$75A2 : ldx #HudL2 : jsr WriteStaticStrGold
    lda #$75E2 : ldx #HudL3 : jsr WriteStaticStrWhite

    ; Subtle right margin architecture badges (cols 26..29)
    lda #$753A : ldx #HudR0 : jsr WriteStaticStrGold
    lda #$757A : ldx #HudR1 : jsr WriteStaticStrWhite
    lda #$75BA : ldx #HudR2 : jsr WriteStaticStrGold
    lda #$75FA : ldx #HudR3 : jsr WriteStaticStrWhite

    ; Controls legend at row 25, col 1 ($7400 + 25*32 + 1 = $7721)
    lda #$7721
    ldx #HudCtrlStr : jsr WriteStaticStrGold
    rts

WriteStaticStrGold:
    sta $2116
    lda #$2040
    bra WriteStaticStrCommon
WriteStaticStrWhite:
    sta $2116
    lda #$2000
WriteStaticStrCommon:
    sta !TMP0
.ws_lp:
    sep #$20
    lda $0000,x
    beq .ws_done
    sec : sbc #$20
    rep #$20
    and #$003F
    ora !TMP0
    sta $2118
    inx
    bra .ws_lp
.ws_done:
    rep #$20
    rts

; ============================================================================
; BuildHeaderRow / DmaHeaderRow: Row 3 " COAT:WHITE/CREAM  SEED:00000 "
; ============================================================================
BuildHeaderRow:
    rep #$30
    ldx #$0000
.clr_hr:
    lda #$2000 : sta !HUD_ROW_BUF,x
    inx : inx : cpx.w #64 : bne .clr_hr

    ; "COAT:" in gold at cols 2..6
    ldx #$0000 : ldy #$0004
.clbl:
    sep #$20 : lda HudCoatLbl,x : beq .cname
    sec : sbc #$20 : rep #$20 : and #$003F : ora #$2040
    sta !HUD_ROW_BUF,y : inx : iny : iny : bra .clbl

.cname:
    ; Coat name (12 chars per entry in CoatNameTbl) in white at cols 7..18
    rep #$20
    lda !TEL_COAT
    asl : asl : sta !TMP0
    asl : clc : adc !TMP0    ; coat * 12
    tax
    ldy.w #14                ; col 7
    lda.w #12 : sta !TMP1
.cn_lp:
    sep #$20 : lda CoatNameTbl,x
    sec : sbc #$20 : rep #$20 : and #$003F : ora #$2000
    sta !HUD_ROW_BUF,y
    inx : iny : iny : dec !TMP1 : bne .cn_lp

    ; "SEED:" in gold at cols 20..24
    ldx #$0000 : ldy.w #40
.slbl:
    sep #$20 : lda HudSeedLbl,x : beq .snum
    sec : sbc #$20 : rep #$20 : and #$003F : ora #$2040
    sta !HUD_ROW_BUF,y : inx : iny : iny : bra .slbl

.snum:
    ; 5-digit decimal seed at cols 25..29 (byte offset 50)
    rep #$20
    lda !TEL_SEED
    ldy.w #50
    jsr WriteDec5
    rts

DmaHeaderRow:
    sep #$20 : lda #$80 : sta $2115
    rep #$20 : lda #$7460 : sta $2116 ; Row 3 ($7400 + 3*32)
    jmp DmaHudBufCommon

; ============================================================================
; BuildStatusRow / DmaStatusRow: Row 24 " GEN  [########]  06.4S  MAN "
; ============================================================================
BuildStatusRow:
    rep #$30
    ldx #$0000
.clr_sr:
    lda #$2000 : sta !HUD_ROW_BUF,x
    inx : inx : cpx.w #64 : bne .clr_sr

    ; State tag at cols 2..6: "MAP  " (0), "GEN  " (1), "READY" (2)
    lda !TEL_STATE
    beq .st_map
    cmp #$0001
    beq .st_gen
    ldx #HudStReady : bra .st_cp
.st_map:
    ldx #HudStMap   : bra .st_cp
.st_gen:
    ldx #HudStGen
.st_cp:
    ldy.w #4                 ; col 2
.st_lp:
    sep #$20 : lda $0000,x : beq .prog_bar
    sec : sbc #$20 : rep #$20 : and #$003F : ora #$2040
    sta !HUD_ROW_BUF,y : inx : iny : iny : bra .st_lp

.prog_bar:
    ; 8-segment progress bar at cols 8..15 (byte offsets 16..30)
    rep #$20
    ldx #$0000               ; i = 0..7
    ldy.w #16
.pb_lp:
    txa
    cmp !TEL_STRIP
    bcc .pb_full
    beq .pb_chk_act
.pb_empty:
    lda #$2088               ; tile 136: empty slot
    bra .pb_st
.pb_chk_act:
    lda !TEL_STATE
    cmp #$0002
    beq .pb_empty
    lda #$208A               ; tile 138: white active slot!
    bra .pb_st
.pb_full:
    lda #$2089               ; tile 137: gold filled slot!
.pb_st:
    sta !HUD_ROW_BUF,y
    iny : iny : inx
    cpx #$0008 : bne .pb_lp

    ; Elapsed time "XX.XS" at cols 18..22 (byte offset 36)
    lda !TEL_SEC10
    ldx.w #100 : ldy.w #36 : jsr WriteDigit
    ldx.w #10  : jsr WriteDigit
    pha
    lda.w #('.'-$20)|$2000 : sta !HUD_ROW_BUF,y : iny : iny
    pla
    clc : adc.w #('0'-$20) : ora #$2000 : sta !HUD_ROW_BUF,y : iny : iny
    lda.w #('S'-$20)|$2040 : sta !HUD_ROW_BUF,y

    ; Mode tag at cols 26..29 (byte offset 52): "AUTO" (gold) or "HOLD" (white)
    lda !AUTO_MODE
    beq .m_hold
    ldx #HudAutoStr : lda #$2040 : bra .m_cp
.m_hold:
    ldx #HudHoldStr : lda #$2000
.m_cp:
    sta !TMP0
    ldy.w #52
.m_lp:
    sep #$20 : lda $0000,x : beq .sr_done
    sec : sbc #$20 : rep #$20 : and #$003F : ora !TMP0
    sta !HUD_ROW_BUF,y : inx : iny : iny : bra .m_lp
.sr_done:
    rep #$20
    rts

DmaStatusRow:
    sep #$20 : lda #$80 : sta $2115
    rep #$20 : lda #$7700 : sta $2116 ; Row 24 ($7400 + 24*32)
DmaHudBufCommon:
    lda #$1801 : sta $4300
    lda.w #!HUD_ROW_BUF : sta $4302
    lda.w #64 : sta $4305
    sep #$20 : lda #$00 : sta $4304
    lda #$01 : sta $420B
    rts

WriteDec5:
    ldx.w #10000 : jsr WriteDigit
    ldx.w #1000  : jsr WriteDigit
    ldx.w #100   : jsr WriteDigit
    ldx.w #10    : jsr WriteDigit
    clc : adc.w #('0'-$20) : ora #$2000
    sta !HUD_ROW_BUF,y : iny : iny
    rts

WriteDigit:
    stx !TMP1
    ldx #$0000
.wd_lp:
    cmp !TMP1 : bcc .wd_done
    sec : sbc !TMP1 : inx : bra .wd_lp
.wd_done:
    pha : txa : clc : adc.w #('0'-$20) : ora #$2000
    sta !HUD_ROW_BUF,y : iny : iny : pla
    rts

; ---- Constant Strings & Data ----
ZeroWord:
    dw $0000
HudBannerStr:
    db "SUPER FX2  PERSIAN CAT GEN", 0
HudCoatLbl:
    db "COAT:", 0
HudSeedLbl:
    db "SEED:", 0
CoatNameTbl:
    db "ANY PERSIAN " ; 0
    db "WHITE/CREAM " ; 1
    db "GINGER/GOLD " ; 2
    db "SILVER/GRAY " ; 3
    db "BLACK/SMOKE " ; 4
    db "CALICO/TABBY" ; 5
HudStMap:   db "MAP  ", 0
HudStGen:   db "GEN  ", 0
HudStReady: db "READY", 0
HudAutoStr: db "AUTO", 0
HudHoldStr: db "HOLD", 0
HudCtrlStr:
    db "A:NEW L/R:COAT </>:SD ST:AUTO", 0
HudL0: db "GSU2", 0
HudL1: db "21MH", 0
HudL2: db " M3 ", 0
HudL3: db "256C", 0
HudR0: db "RGAN", 0
HudR1: db "INT8", 0
HudR2: db "64PX", 0
HudR3: db "1993", 0

; ============================================================================
; Relocatable WRAM Routines (copied to $7E:0200 — runs while SuperFX RON=1!)
; ============================================================================
WramCodeSrc:
base $0200
WramNmiDest:
    php
    rep #$30
    pha
    sep #$20
    lda $4210
    rep #$20
    inc !TEL_VBLANKS
    lda #$0001
    sta !NMI_FLAG
    ; Process newly pressed joypad buttons at 60Hz even while GSU-2 is running!
    sep #$20
.nmi_joy:
    lda $4212
    and #$01
    bne .nmi_joy
    rep #$20
    lda $4218
    sta !JOY_CUR
    eor !JOY_PREV
    and !JOY_CUR
    sta !JOY_NEW
    lda !JOY_CUR
    sta !JOY_PREV
    lda !JOY_NEW
    bne .nmi_has
    jmp .nmi_done
.nmi_has:
    ; A ($0080) or Right ($0100): seed += 1
    and #$0180
    beq .nj_l
    inc !PEND_SEED
    lda #$0001 : sta !RESTART_REQ
.nj_l:
    lda !JOY_NEW : and #$0200
    beq .nj_u
    dec !PEND_SEED
    lda #$0001 : sta !RESTART_REQ
.nj_u:
    lda !JOY_NEW : and #$0800
    beq .nj_d
    lda !PEND_SEED : clc : adc #$0010 : sta !PEND_SEED
    lda #$0001 : sta !RESTART_REQ
.nj_d:
    lda !JOY_NEW : and #$0400
    beq .nj_r
    lda !PEND_SEED : sec : sbc #$0010 : sta !PEND_SEED
    lda #$0001 : sta !RESTART_REQ
.nj_r:
    lda !JOY_NEW : and #$2010
    beq .nj_lb
    lda !PEND_COAT : inc a
    cmp #$0006 : bcc .nj_sc
    lda #$0000
.nj_sc:
    sta !PEND_COAT
    lda #$0001 : sta !RESTART_REQ
.nj_lb:
    lda !JOY_NEW : and #$0020
    beq .nj_st
    lda !PEND_COAT
    bne .nj_dc
    lda #$0006
.nj_dc:
    dec a
    sta !PEND_COAT
    lda #$0001 : sta !RESTART_REQ
.nj_st:
    lda !JOY_NEW : and #$1000
    beq .nmi_done
    lda !AUTO_MODE : eor #$0001
    sta !AUTO_MODE : sta !AUTO_EXPORT
    lda.w #60 : sta !AUTO_WAIT
    lda #$0001 : sta !AUTO_DIRTY
.nmi_done:
    pla
    plp
    rti

WramRunGsuDest:
    rep #$20
    lda #$8000
    sta $301E                ; R15 = $8000 -> starts GSU-2!
    sep #$20
.wait_gsu:
    lda $3030                ; SFR bit 5 ($20) = G (GSU Running)
    and #$20
    bne .wait_gsu
    lda #$03                 ; RON=0, RAN=0, HT=00, MD=11
    sta $303A
    rts
base off
WramCodeEnd:

; Include 4bpp HUD font + frame + progress bar + cat icon (4480 B) in Bank $00
HudFontData:
    incbin "../out/hud_font.bin"

; ============================================================================
; Bank $01: SuperFX GSU-2 StyleConvNeXt-R3GAN Engine ($01:8000..$01:9FFF)
; ============================================================================
incsrc "gsu_catgan.asm"

; Pad code base to exact 64 KB ($01:FFFF); Bank $41 + weights patched by build.py!
org $01FFFF
    db $00
