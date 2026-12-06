; ============================================================================
; SUPER FX2 // PERSIAN DIFFUSER (1993 SNES + GSU-2 @ 21.47 MHz)
; ============================================================================
; Real Multi-Step 64x64 Pixel Diffusion (Rectified Flow) on 1993 Hardware
; Main CPU: Ricoh 5A22 (65C816 @ 3.58 MHz)
; Coprocessor: SuperFX GSU-2 @ 21.47 MHz (src/gsu_diff.asm)
; Display: Mode 3 (BG1 = 8bpp 128x128 2x-scaled 64x64 diffusion viewport,
;                  BG2 = 4bpp 16-color WRAM HDMA beveled 1993 SuperFX HUD)
; Controls:
;   A           : New seed (seed + 1), start from pure RGB static & denoise
;   L / R / SEL : Cycle coat class (ANY, WHITE, GINGER, SILVER, BLACK, CALICO)
;   Left / Right: Step seed -1 / +1
;   Up / Down   : Step seed +16 / -16
;   X           : Toggle 6-STEP HQ vs 4-STEP FAST
;   Start       : Toggle AUTO gallery mode (cycles seeds & coats)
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

; Telemetry block ($0010..$0041 — inspected by verify_rom.py!)
!TEL_VBLANKS = $10      ; total 60Hz VBlanks elapsed
!TEL_CATS    = $12      ; total complete Persian cats denoised
!TEL_LASTVBL = $14      ; exact VBlanks taken by last full diffusion run
!TEL_SEED    = $16      ; active uint16 seed (starts at 1!)
!TEL_COAT    = $18      ; active coat class (0..5)
!TEL_STEP    = $1A      ; completed denoising steps (0..TEL_NSTEPS)
!TEL_STATE   = $1C      ; 0 = NOISE (step 0), 1 = DENOISING, 2 = READY
!TEL_SEC10   = $1E      ; elapsed time in tenths of a second
!TEL_NSTEPS  = $20      ; active total steps (6 = HQ, 4 = FAST)
!TEL_STRIP   = $22      ; active scan-wave strips completed in current step (0..8)
!START_VBL   = $24      ; VBlank count at start of current cat
!AUTO_MODE   = $26      ; 0 = manual hold, 1 = auto-gallery
!AUTO_WAIT   = $28      ; VBlank countdown before next auto cat
!RESTART_REQ = $2A      ; 1 = user changed seed/coat/steps, restart immediately
!CUR_STEP    = $2C      ; denoising step loop index 0..TEL_NSTEPS-1
!CUR_STRIP   = $2E      ; strip loop index 0..7
!AUTO_EXPORT = $30      ; mirrors AUTO_MODE at $30 slot
!PEND_SEED   = $32      ; 60Hz NMI-accumulated target seed
!PEND_COAT   = $34      ; 60Hz NMI-accumulated target coat (0..5)
!PEND_FAST   = $36      ; 0 = 6-STEP HQ, 1 = 4-STEP FAST (toggled by X!)
!AUTO_DIRTY  = $38      ; 1 = START toggled AUTO_MODE, redraw status row
!DMA_SRC     = $3A      ; SRAM source offset for strip/full DMA
!DMA_DST     = $3C      ; VRAM word dest for strip/full DMA
!STEP_VBL    = $3E      ; exact VBlanks taken by last single denoising step
!STEP_START  = $40      ; VBlank count at start of current step

!HUD_ROW_BUF = $0380    ; 64-byte (32-tile) staging buffer in WRAM for BG2 HUD DMA
!CAT_PAL12   = $03C0    ; 24-byte copy of Cat CGRAM 4..15 for HDMA viewport restore
!HDMA_CH1    = $0400    ; 64B WRAM HDMA table for CGRAM 4..6 (Channel 1)
!HDMA_CH2    = $0440    ; 64B WRAM HDMA table for CGRAM 7..9 (Channel 2)
!HDMA_CH3    = $0480    ; 64B WRAM HDMA table for CGRAM 10..12 (Channel 3)
!HDMA_CH4    = $04C0    ; 64B WRAM HDMA table for CGRAM 13..15 (Channel 4)

; ---- SNES SuperFX LoROM Header ($00:FFB0..$00:FFFF) ----
org $00FFB0
    db "01"                  ; Maker code
    db "PFDF"                ; Game code
    db 0,0,0,0,0,0           ; Reserved
    db $00                   ; Expansion Flash size (none)
    db $06                   ; Expansion RAM size: 64 KB ($70:0000-$70:FFFF)
    db $00, $00              ; Special version, chipset subtype

org $00FFC0
    db "SUPERFX PERSIAN DIFF " ; 21-byte SNES ROM header title
    db $20                   ; Slow LoROM
    db $15                   ; SuperFX + RAM + Battery
    db $09                   ; ROM size: 512 KB (patched by build.py)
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

    ; ---- Configure PPU Mode 3 (BG1 8bpp 128x128 Diffusion + BG2 4bpp HUD) ----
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

    ; Upload BG2 4bpp HUD font + 1993 SuperFX chrome & SNES button tiles (8192 B) -> VRAM $6000
    rep #$20
    lda #$6000
    sta $2116
    lda #$1801
    sta $4300
    lda #HudFontData
    sta $4302
    lda #8192
    sta $4305
    sep #$20
    lda #$00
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
    lda #$0100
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

    ; Draw static HUD banner, centered 128x128 CRT bevel frame, side rails, controls
    jsr DrawStaticHud

    ; Initialize state: seed = 7 (curated boot Persian cat!), coat = 0 (ANY), 6-STEP HQ, manual mode
    rep #$20
    lda #$0007
    sta !TEL_SEED
    sta !PEND_SEED
    stz !TEL_COAT
    stz !PEND_COAT
    stz !PEND_FAST
    lda #$0006
    sta !TEL_NSTEPS
    stz !TEL_CATS
    stz !TEL_STEP
    stz !TEL_STRIP
    stz !TEL_STATE
    stz !TEL_SEC10
    stz !AUTO_MODE
    stz !AUTO_EXPORT
    stz !RESTART_REQ

    ; Build & arm 4-channel WRAM CGRAM HDMA ($7E:0400..$04FF -> Channels 1..4)
    ; Swaps CGRAM 4..15 to full 16-color HUD on Header (y=3..42) & Footer (y=179..223)
    ; while preserving 100% bit-exact Cat CGRAM 0..255 on Viewport (y=45..176)!
    jsr InitAndBuildHdma

    jsr BuildHeaderRow
    jsr DmaHeaderRow
    jsr BuildStatusRow
    jsr DmaStatusRow

    ; Enable NMI + Auto-Joypad Read ($4200 = $81), WRAM CGRAM HDMA ($420C = $1E), screen ON!
    sep #$20
    lda #$81
    sta $4200
    jsr WaitVBlank
    sep #$20
    lda #$1E
    sta $420C
    lda #$0F
    sta $2100

; ============================================================================
; MAIN MULTI-STEP STREAMING DIFFUSION LOOP
; ============================================================================
StartNewCat:
    rep #$20
    sei
    lda !PEND_SEED
    sta !TEL_SEED
    lda !PEND_COAT
    sta !TEL_COAT
    lda !PEND_FAST
    beq .use_6stp
    lda #$0004
    bra .set_nstp
.use_6stp:
    lda #$0006
.set_nstp:
    sta !TEL_NSTEPS
    stz !RESTART_REQ
    cli

    stz !TEL_STEP
    stz !TEL_STRIP
    stz !TEL_STATE           ; state 0 = NOISE (Step 0)
    stz !TEL_SEC10
    lda !TEL_VBLANKS
    sta !START_VBL

    ; Update Header (Coat + Seed) & Status Row (NOISE / STP 0/N)
    jsr BuildHeaderRow
    jsr WaitVBlank
    jsr DmaHeaderRow
    jsr BuildStatusRow
    jsr DmaStatusRow

    ; ---- STEP 0: GSU-2 On-Chip Noise Init + Immediate Full 64x64 Static Render! ----
    rep #$20
    lda #$0000
    sta $700000              ; V_CMD = 0 (Init Noise + Plot full 64x64)
    lda !TEL_SEED
    sta $700002              ; V_SEED
    lda !TEL_COAT
    sta $700004              ; V_COAT
    jsr RunGsuAndWait

    ; DMA entire 16 KB static framebuffer to VRAM in 4 clean VBlanks (~66ms, zero flicker!)
    jsr DmaFullFbToVram

    jsr PollJoypad
    rep #$20
    lda !RESTART_REQ
    beq .begin_diff
    jmp StartNewCat

.begin_diff:
    ; ---- STEPS 1..N: Multi-Step Real U-Net Denoising with Live 8-Strip Scan-Wave! ----
    lda #$0001
    sta !TEL_STATE           ; state 1 = DENOISING
    stz !CUR_STEP

.step_loop:
    rep #$20
    lda !TEL_VBLANKS
    sta !STEP_START
    stz !TEL_STRIP

    ; Look up (t_slot, alpha_q15) for !CUR_STEP in active 6-step or 4-step schedule!
    lda !CUR_STEP
    asl
    tax
    lda !TEL_NSTEPS
    cmp #$0004
    beq .ld_s4
    lda Sched6Slot,x
    sta $700006              ; V_TSLOT
    lda Sched6Alpha,x
    sta $700008              ; V_ALPHA
    bra .sched_ok
.ld_s4:
    lda Sched4Slot,x
    sta $700006              ; V_TSLOT
    lda Sched4Alpha,x
    sta $700008              ; V_ALPHA
.sched_ok:
    lda !TEL_COAT
    sta $700004              ; V_COAT

    ; Update HUD immediately to show active step pulsing (e.g. STP 1/6)
    jsr ComputeElapsedSec10
    jsr BuildStatusRow
    jsr WaitVBlank
    jsr DmaStatusRow

    ; Phase A: V_CMD = 1 (Style Copy + Encoder 32->16->8->4)
    rep #$20
    lda #$0001
    sta $700000              ; V_CMD = 1
    jsr RunGsuAndWait

    jsr ComputeElapsedSec10
    jsr BuildStatusRow
    jsr WaitVBlank
    jsr DmaStatusRow
    jsr PollJoypad
    rep #$20
    lda !RESTART_REQ
    beq .do_cmd2
    jmp StartNewCat

.do_cmd2:
    ; Phase B: V_CMD = 2 (Bottleneck 4x4 + Global Decoder 8->16)
    rep #$20
    lda #$0002
    sta $700000              ; V_CMD = 2
    jsr RunGsuAndWait

    jsr ComputeElapsedSec10
    jsr BuildStatusRow
    jsr WaitVBlank
    jsr DmaStatusRow
    jsr PollJoypad
    rep #$20
    lda !RESTART_REQ
    beq .do_strips
    jmp StartNewCat

.do_strips:
    ; Phase C: V_CMD = 3 (8 Horizontal Strips -> Live Top-to-Bottom Denoising Scan-Wave!)
    rep #$20
    stz !CUR_STRIP
.strip_loop:
    rep #$20
    lda #$0003
    sta $700000              ; V_CMD = 3
    lda !CUR_STRIP
    sta $70000A              ; V_STRIP (0..7)
    jsr RunGsuAndWait

    ; Advance strip LED + live timer, DMA freshly denoised 16px strip directly to VRAM!
    rep #$20
    lda !CUR_STRIP
    inc a
    sta !TEL_STRIP
    jsr ComputeElapsedSec10
    jsr BuildStatusRow
    jsr WaitVBlank
    jsr DmaCurrentStrip
    jsr DmaStatusRow

    jsr PollJoypad
    rep #$20
    lda !RESTART_REQ
    beq .next_strip
    jmp StartNewCat
.next_strip:
    lda !CUR_STRIP
    inc a
    sta !CUR_STRIP
    cmp #$0008
    bcc .strip_loop

    ; Step completed! Record exact single-step VBlanks & increment !TEL_STEP
    rep #$20
    lda !TEL_VBLANKS
    sec : sbc !STEP_START
    sta !STEP_VBL
    lda !CUR_STEP
    inc a
    sta !TEL_STEP
    sta !CUR_STEP
    cmp !TEL_NSTEPS
    bcs .all_done
    jmp .step_loop

.all_done:
    ; ---- COMPLETE! Record exact total VBlanks & light emerald READY bar! ----
    rep #$20
    lda #$0002
    sta !TEL_STATE           ; state 2 = READY
    lda !TEL_VBLANKS
    sec : sbc !START_VBL
    sta !TEL_LASTVBL
    inc !TEL_CATS
    jsr ComputeElapsedSec10
    jsr BuildStatusRow
    jsr WaitVBlank
    jsr DmaStatusRow

    ; Auto-gallery hold (~180 VBlanks = 3.0s)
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
    ; Auto-gallery: advance BOTH seed + 1 and coat (0..5) to showcase all coats!
    sei
    inc !PEND_SEED
    lda !PEND_COAT
    inc a
    cmp #$0006
    bcc .ag_sc
    lda #$0000
.ag_sc:
    sta !PEND_COAT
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
; DmaFullFbToVram: DMA entire 16 KB ($70:0400..$43FF) -> VRAM $0000 in 4 VBlanks
; (4,096 B/VBlank fits well inside 5.5 KB NTSC VBlank budget — zero flicker!)
; ============================================================================
DmaFullFbToVram:
    rep #$20
    lda #$0400
    sta !DMA_SRC
    stz !DMA_DST
    lda #$0004
    sta !TMP1
.fb_chunk:
    jsr WaitVBlank
    sep #$20
    lda #$80
    sta $2115
    rep #$20
    lda !DMA_DST
    sta $2116
    lda #$1801
    sta $4300
    lda !DMA_SRC
    sta $4302
    lda #$1000               ; 4,096 bytes per VBlank
    sta $4305
    sep #$20
    lda #$70
    sta $4304
    lda #$01
    sta $420B
    rep #$20
    lda !DMA_SRC
    clc : adc #$1000
    sta !DMA_SRC
    lda !DMA_DST
    clc : adc #$0800         ; +2048 words = +4096 bytes
    sta !DMA_DST
    dec !TMP1
    bne .fb_chunk
    rts

; ============================================================================
; DmaCurrentStrip: DMA 16 columns x 128 B = 2,048 B for strip !CUR_STRIP
; Column c (0..15) of strip s (0..7):
;   SRAM: $70:0400 + c*1024 + s*128   |   VRAM word: c*512 + s*64
; Fits cleanly in ONE 38-scanline VBlank (~13 scanlines)!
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
; ComputeElapsedSec10: !TEL_SEC10 = (TEL_VBLANKS - START_VBL) / 6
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
; InitAndBuildHdma: Build 4 WRAM HDMA tables ($7E:0400..$04FF) & configure
; Channels 1..4 to swap CGRAM 4..15 to 16-color HUD outside Viewport y=48..175!
; ============================================================================
InitAndBuildHdma:
    sep #$20
    rep #$10
    ldx #$0000
.cp_catpal:
    lda $418008,x
    sta !CAT_PAL12,x
    inx
    cpx.w #24
    bne .cp_catpal

    lda #$03
    sta $4310 : sta $4320 : sta $4330 : sta $4340
    lda #$21
    sta $4311 : sta $4321 : sta $4331 : sta $4341
    lda #$7E
    sta $4314 : sta $4324 : sta $4334 : sta $4344
    rep #$20
    lda.w #!HDMA_CH1 : sta $4312
    lda.w #!HDMA_CH2 : sta $4322
    lda.w #!HDMA_CH3 : sta $4332
    lda.w #!HDMA_CH4 : sta $4342

    rep #$30
    ldx #$0000
    ldy.w #!HDMA_CH1
    lda #$0004
    sta !TMP0
.hch_lp:
    phy
    sep #$20
    ; Header Zone (y=3..42): load HUD c+0 (1), c+1 (1), c+2 (40)
    lda #1  : sta $0000,y : lda !TMP0 : sta $0001,y : sta $0002,y
    lda HudHdmaPal+0,x : sta $0003,y : lda HudHdmaPal+1,x : sta $0004,y
    lda #1  : sta $0005,y : lda !TMP0 : inc a : sta $0006,y : sta $0007,y
    lda HudHdmaPal+2,x : sta $0008,y : lda HudHdmaPal+3,x : sta $0009,y
    lda #40 : sta $000A,y : lda !TMP0 : inc a : inc a : sta $000B,y : sta $000C,y
    lda HudHdmaPal+4,x : sta $000D,y : lda HudHdmaPal+5,x : sta $000E,y

    ; Viewport Zone (y=45..176): restore exact Cat CGRAM c+0 (1), c+1 (1), c+2 (127+5)
    lda #1  : sta $000F,y : lda !TMP0 : sta $0010,y : sta $0011,y
    lda !CAT_PAL12+0,x : sta $0012,y : lda !CAT_PAL12+1,x : sta $0013,y
    lda #1  : sta $0014,y : lda !TMP0 : inc a : sta $0015,y : sta $0016,y
    lda !CAT_PAL12+2,x : sta $0017,y : lda !CAT_PAL12+3,x : sta $0018,y
    lda #127 : sta $0019,y : lda !TMP0 : inc a : inc a : sta $001A,y : sta $001B,y
    lda !CAT_PAL12+4,x : sta $001C,y : lda !CAT_PAL12+5,x : sta $001D,y
    lda #5  : sta $001E,y : lda !TMP0 : inc a : inc a : sta $001F,y : sta $0020,y
    lda !CAT_PAL12+4,x : sta $0021,y : lda !CAT_PAL12+5,x : sta $0022,y

    ; Footer Zone (y=179..223): load HUD c+0 (1), c+1 (1), c+2 (1) + terminator
    lda #1  : sta $0023,y : lda !TMP0 : sta $0024,y : sta $0025,y
    lda HudHdmaPal+0,x : sta $0026,y : lda HudHdmaPal+1,x : sta $0027,y
    lda #1  : sta $0028,y : lda !TMP0 : inc a : sta $0029,y : sta $002A,y
    lda HudHdmaPal+2,x : sta $002B,y : lda HudHdmaPal+3,x : sta $002C,y
    lda #1  : sta $002D,y : lda !TMP0 : inc a : inc a : sta $002E,y : sta $002F,y
    lda HudHdmaPal+4,x : sta $0030,y : lda HudHdmaPal+5,x : sta $0031,y
    lda #0  : sta $0032,y

    rep #$20
    ply
    tya : clc : adc #$0040 : tay
    txa : clc : adc #$0006 : tax
    lda !TMP0 : clc : adc #$0003 : sta !TMP0
    cmp #$0010
    bcs .hch_done
    jmp .hch_lp
.hch_done:
    rts

; ============================================================================
; DrawStaticHud: Sleek 1993 Argonaut/Nintendo SuperFX Retail Console UI
; ============================================================================
DrawStaticHud:
    sep #$20
    lda #$80
    sta $2115
    rep #$20

    ; ---- Header Panel Top Bevel (Row 1: $7420..$743F) ----
    lda #$7420
    jsr DrawPanelTopBevel

    ; ---- Header Row 2 ($7440..$745F): [CAT] SUPER FX2 <> PERSIAN DIFFUSER [CAT] ----
    lda #$7440
    sta $2116
    lda #$20D6               ; col 0: panel left cap
    sta $2118
    lda #$20E7               ; col 1: 4bpp multi-color Persian cat emblem
    sta $2118
    lda #$2040               ; col 2: panel fill
    sta $2118
    ldx #HudBrandA : jsr StreamStrGold   ; cols 3..11: "SUPER FX2" (9)
    lda #$20DC               ; col 12: gold diamond separator
    sta $2118
    ldx #HudBrandB : jsr StreamStrGold   ; cols 13..28: "PERSIAN DIFFUSER" (16)
    lda #$2040               ; col 29: panel fill
    sta $2118
    lda #$20E7               ; col 30: 4bpp multi-color Persian cat emblem
    sta $2118
    lda #$20D7               ; col 31: panel right cap
    sta $2118

    ; ---- Header Panel Bottom Bevel (Row 4: $7480..$749F) ----
    lda #$7480
    jsr DrawPanelBotBevel

    ; ---- CRT Viewport Top Bevel Frame (Row 5, cols 7..24: $74A7) ----
    lda #$74A7
    sta $2116
    lda #$20C4
    sta $2118
    ldx.w #7
    lda #$20C0
.top_l:
    sta $2118 : dex : bne .top_l
    lda #$20C8 : sta $2118
    lda #$20C9 : sta $2118
    ldx.w #7
    lda #$20C0
.top_r:
    sta $2118 : dex : bne .top_r
    lda #$20C5 : sta $2118

    ; ---- CRT Viewport Bottom Bevel Frame (Row 22, cols 7..24: $76C7) ----
    lda #$76C7
    sta $2116
    lda #$20C6
    sta $2118
    ldx.w #7
    lda #$20C1
.bot_l:
    sta $2118 : dex : bne .bot_l
    lda #$20CA : sta $2118
    lda #$20CB : sta $2118
    ldx.w #7
    lda #$20C1
.bot_r:
    sta $2118 : dex : bne .bot_r
    lda #$20C7 : sta $2118

    ; ---- CRT Viewport Left & Right Bevel Rails (Rows 6..21, cols 7 and 24) ----
    ldy.w #6
.side_lp:
    tya : asl : asl : asl : asl : asl
    clc : adc #$7407
    sta $2116
    lda #$20C2
    sta $2118
    tya : asl : asl : asl : asl : asl
    clc : adc #$7418
    sta $2116
    lda #$20C3
    sta $2118
    iny : cpy.w #22 : bne .side_lp

    ; ---- Left Live Denoising Step LED Rail Caps (col 3, rows 10 & 17) ----
    lda #$7543 : sta $2116 : lda #$20CC : sta $2118 ; row 10: top cap
    lda #$7623 : sta $2116 : lda #$20CF : sta $2118 ; row 17: bottom cap

    ; ---- Right Live 8-Strip Scan-Wave Beam Rail Caps (col 28, rows 9 & 18) ----
    lda #$753C : sta $2116 : lda #$20CC : sta $2118 ; row 9: top cap
    lda #$765C : sta $2116 : lda #$20CF : sta $2118 ; row 18: bottom cap

    ; ---- Footer Command Dock Top Bevel (Row 23: $76E0..$76FF) ----
    lda #$76E0
    jsr DrawPanelTopBevel

    ; ---- Footer Row 25 ($7720..$773F): Colored Pixel-Art SNES Button Controls ----
    ; [A]NEW [L][R]COAT [D-PAD]SEED [X]STEP [ST]AUTO (exact 30 inner cols 1..30!)
    lda #$7720
    sta $2116
    lda #$20D6 : sta $2118                   ; col 0: panel left cap
    lda #$20DE : sta $2118                   ; col 1: [A] emerald button
    ldx #HudCtrlNew  : jsr StreamStrSilver   ; cols 2..5: "NEW "
    lda #$20E1 : sta $2118                   ; col 6: [L] lavender
    lda #$20E2 : sta $2118                   ; col 7: [R] lavender
    ldx #HudCtrlCoat : jsr StreamStrSilver   ; cols 8..12: "COAT "
    lda #$20DD : sta $2118                   ; col 13: [D-PAD] cross
    ldx #HudCtrlSeed : jsr StreamStrSilver   ; cols 14..18: "SEED "
    lda #$20E0 : sta $2118                   ; col 19: [X] sky-blue button
    ldx #HudCtrlStep : jsr StreamStrSilver   ; cols 20..24: "STEP "
    lda #$20E5 : sta $2118                   ; col 25: [ST left]
    lda #$20E6 : sta $2118                   ; col 26: [ST right]
    ldx #HudCtrlAuto : jsr StreamStrSilver   ; cols 27..30: "AUTO"
    lda #$20D7 : sta $2118                   ; col 31: panel right cap

    ; ---- Footer Command Dock Bottom Bevel (Row 26: $7740..$775F) ----
    lda #$7740
    jsr DrawPanelBotBevel
    rts

DrawPanelTopBevel:
    sta $2116
    lda #$20D4 : sta $2118
    ldx.w #30
    lda #$20D3
.ptb_lp:
    sta $2118 : dex : bne .ptb_lp
    lda #$20D5 : sta $2118
    rts

DrawPanelBotBevel:
    sta $2116
    lda #$20D9 : sta $2118
    ldx.w #30
    lda #$20D8
.pbb_lp:
    sta $2118 : dex : bne .pbb_lp
    lda #$20DA : sta $2118
    rts

StreamStrGold:
    lda #$2040
    bra StreamStrCommon
StreamStrSilver:
    lda #$2080
StreamStrCommon:
    sta !TMP0
.ss_lp:
    sep #$20
    lda $0000,x
    beq .ss_done
    sec : sbc #$20
    rep #$20
    and #$003F
    ora !TMP0
    sta $2118
    inx
    bra .ss_lp
.ss_done:
    rep #$20
    rts

; ============================================================================
; BuildHeaderRow / DmaHeaderRow: Row 3 on Dark Slate Panel
;   "COAT:ANY PERSIAN  | SEED:00001"
; ============================================================================
BuildHeaderRow:
    rep #$30
    ldx #$0000
.clr_hr:
    lda #$2040 : sta !HUD_ROW_BUF,x
    inx : inx : cpx.w #64 : bne .clr_hr
    lda #$20D6 : sta !HUD_ROW_BUF+0
    lda #$20D7 : sta !HUD_ROW_BUF+62

    ldx #$0000 : ldy #$0002
.clbl:
    sep #$20 : lda HudCoatLbl,x : beq .cname
    sec : sbc #$20 : rep #$20 : and #$003F : ora #$2080
    sta !HUD_ROW_BUF,y : inx : iny : iny : bra .clbl

.cname:
    rep #$20
    lda !TEL_COAT
    asl : asl : sta !TMP0
    asl : clc : adc !TMP0    ; coat * 12
    tax
    ldy.w #12                ; col 6
    lda.w #12 : sta !TMP1
.cn_lp:
    sep #$20 : lda CoatNameTbl,x
    cmp #$20 : beq .cn_sp
    sec : sbc #$20 : rep #$20 : and #$003F : ora #$2000
    bra .cn_st
.cn_sp:
    rep #$20 : lda #$2040
.cn_st:
    sta !HUD_ROW_BUF,y
    inx : iny : iny : dec !TMP1 : bne .cn_lp

    rep #$20
    lda #$20DB : sta !HUD_ROW_BUF+36 ; col 18: engraved vertical divider

    ldx #$0000 : ldy.w #40           ; col 20
.slbl:
    sep #$20 : lda HudSeedLbl,x : beq .snum
    sec : sbc #$20 : rep #$20 : and #$003F : ora #$2080
    sta !HUD_ROW_BUF,y : inx : iny : iny : bra .slbl

.snum:
    rep #$20
    lda !TEL_SEED
    ldy.w #50                        ; col 25
    jsr WriteDec5
    rts

DmaHeaderRow:
    sep #$20 : lda #$80 : sta $2115
    rep #$20 : lda #$7460 : sta $2116 ; Row 3
    jmp DmaHudBufCommon

; ============================================================================
; BuildStatusRow / DmaStatusRow: Row 24 on Dark Slate Panel + Dual Side LEDs!
;   [LED] STP 3/6 [######] 14.2S | [6STP] / [4STP] / [AUTO]
; ============================================================================
BuildStatusRow:
    rep #$30
    ldx #$0000
.clr_sr:
    lda #$2040 : sta !HUD_ROW_BUF,x
    inx : inx : cpx.w #64 : bne .clr_sr
    lda #$20D6 : sta !HUD_ROW_BUF+0
    lda #$20D7 : sta !HUD_ROW_BUF+62

    ; Col 1: Status LED (Emerald READY vs Sky-Blue NOISE/DENOISING)
    lda !TEL_STATE
    cmp #$0002
    beq .led_rdy
    lda #$20E9
    bra .led_st
.led_rdy:
    lda #$20E8
.led_st:
    sta !HUD_ROW_BUF+2

    ; Cols 2..8 (7 chars): "NOISE  " (state 0), "STP k/N" (state 1), "READY  " (state 2)
    lda !TEL_STATE
    beq .st_noise
    cmp #$0002
    beq .st_ready
    ; Active denoising step: "STP " + (CUR_STEP+1) + "/" + NSTEPS
    lda.w #('S'-$20)|$2040 : sta !HUD_ROW_BUF+4
    lda.w #('T'-$20)|$2040 : sta !HUD_ROW_BUF+6
    lda.w #('P'-$20)|$2040 : sta !HUD_ROW_BUF+8
    lda #$2040             : sta !HUD_ROW_BUF+10
    lda !CUR_STEP : inc a
    clc : adc.w #('0'-$20) : ora #$2000 : sta !HUD_ROW_BUF+12
    lda.w #('/'-$20)|$2080 : sta !HUD_ROW_BUF+14
    lda !TEL_NSTEPS
    clc : adc.w #('0'-$20) : ora #$2000 : sta !HUD_ROW_BUF+16
    bra .prog_bar

.st_noise:
    ldx #HudStNoise : bra .st_cp
.st_ready:
    ldx #HudStReady
.st_cp:
    ldy.w #4
.st_lp:
    sep #$20 : lda $0000,x : beq .prog_bar
    sec : sbc #$20 : rep #$20 : and #$003F : ora #$2040
    sta !HUD_ROW_BUF,y : inx : iny : iny : bra .st_lp

.prog_bar:
    ; Graphical beveled step progress bar (cols 9..16 for 6-step, cols 10..15 for 4-step!)
    rep #$20
    lda !TEL_NSTEPS
    cmp #$0004
    beq .pb_4setup
    lda #$20EA : sta !HUD_ROW_BUF+18 ; col 9: left chrome endcap
    lda #$20EB : sta !HUD_ROW_BUF+32 ; col 16: right chrome endcap
    ldy.w #20                        ; col 10..15 (6 segments)
    bra .pb_go
.pb_4setup:
    lda #$20EA : sta !HUD_ROW_BUF+20 ; col 10: left chrome endcap
    lda #$20EB : sta !HUD_ROW_BUF+30 ; col 15: right chrome endcap
    ldy.w #22                        ; col 11..14 (4 segments)
.pb_go:
    ldx #$0000
.pb_lp:
    txa
    cmp !TEL_STEP
    bcc .pb_full
    beq .pb_chk_act
.pb_empty:
    lda #$20EC               ; recessed empty slot
    bra .pb_st
.pb_chk_act:
    lda !TEL_STATE
    cmp #$0001
    bne .pb_empty
    lda #$20EE               ; sky-blue active pulse slot!
    bra .pb_st
.pb_full:
    lda !TEL_STATE
    cmp #$0002
    beq .pb_done_grn
    lda #$20ED               ; warm gold completed step slot
    bra .pb_st
.pb_done_grn:
    lda #$20EF               ; emerald completed glow slot!
.pb_st:
    sta !HUD_ROW_BUF,y
    iny : iny : inx
    txa : cmp !TEL_NSTEPS : bne .pb_lp

    ; Elapsed time "XX.XS" at cols 18..22
    lda !TEL_SEC10
    ldx.w #100 : ldy.w #36 : jsr WriteDigit
    ldx.w #10  : jsr WriteDigit
    pha
    lda.w #('.'-$20)|$2000 : sta !HUD_ROW_BUF,y : iny : iny
    pla
    clc : adc.w #('0'-$20) : ora #$2000 : sta !HUD_ROW_BUF,y : iny : iny
    lda.w #('S'-$20)|$2080 : sta !HUD_ROW_BUF,y

    ; Col 24: Engraved vertical divider
    lda #$20DB : sta !HUD_ROW_BUF+48

    ; Cols 26..29: 4-Tile Illuminated Hardware Pill ([AUTO] emerald, [6STP] gold, [4STP] cyan!)
    lda !AUTO_MODE
    bne .m_auto
    lda !TEL_NSTEPS
    cmp #$0004
    beq .m_4stp
    lda #$20F4 : sta !HUD_ROW_BUF+52 ; [6STP]
    lda #$20F5 : sta !HUD_ROW_BUF+54
    lda #$20F6 : sta !HUD_ROW_BUF+56
    lda #$20F7 : sta !HUD_ROW_BUF+58
    rts
.m_4stp:
    lda #$20F8 : sta !HUD_ROW_BUF+52 ; [4STP]
    lda #$20F9 : sta !HUD_ROW_BUF+54
    lda #$20FA : sta !HUD_ROW_BUF+56
    lda #$20FB : sta !HUD_ROW_BUF+58
    rts
.m_auto:
    lda #$20F0 : sta !HUD_ROW_BUF+52 ; [AUTO]
    lda #$20F1 : sta !HUD_ROW_BUF+54
    lda #$20F2 : sta !HUD_ROW_BUF+56
    lda #$20F3 : sta !HUD_ROW_BUF+58
    rts

DmaStatusRow:
    sep #$20 : lda #$80 : sta $2115
    rep #$20 : lda #$7700 : sta $2116 ; Row 24
    jsr DmaHudBufCommon

    ; ---- Left Rail: Live Vertical Step LEDs (col 3, rows 11..16) ----
    rep #$20
    ldx #$0000
    lda #$7563               ; row 11, col 3 ($7400 + 11*32 + 3)
    sta !TMP0
.ls_lp:
    lda !TMP0
    sta $2116
    txa
    cmp !TEL_NSTEPS
    bcs .ls_rib              ; in 4-step mode, rows 15..16 show clean steel rib!
    cmp !TEL_STEP
    bcc .ls_gold
    beq .ls_chk
.ls_dim:
    lda #$20D0               ; unfilled slot
    bra .ls_wr
.ls_chk:
    lda !TEL_STATE
    cmp #$0001
    bne .ls_dim
    lda #$20D2               ; active step white pulse!
    bra .ls_wr
.ls_gold:
    lda #$20D1               ; completed step gold LED!
    bra .ls_wr
.ls_rib:
    lda #$20CD               ; sleek vertical steel rib
.ls_wr:
    sta $2118
    lda !TMP0 : clc : adc #$0020 : sta !TMP0
    inx : cpx #$0006 : bne .ls_lp

    ; ---- Right Rail: Live 8-Strip Denoising Scan-Wave Beam LEDs (col 28, rows 10..17) ----
    rep #$20
    ldx #$0000
    lda #$755C               ; row 10, col 28
    sta !TMP0
.vs_lp:
    lda !TMP0
    sta $2116
    txa
    cmp !TEL_STRIP
    bcc .vs_gold
    beq .vs_chk
.vs_dim:
    lda #$20D0
    bra .vs_wr
.vs_chk:
    lda !TEL_STATE
    cmp #$0001
    bne .vs_dim
    lda #$20D2               ; active scan-wave white pulse!
    bra .vs_wr
.vs_gold:
    lda #$20D1               ; freshly denoised strip gold LED!
.vs_wr:
    sta $2118
    lda !TMP0 : clc : adc #$0020 : sta !TMP0
    inx : cpx #$0008 : bne .vs_lp
    rts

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

; ---- Schedule Tables (PFDF v1 exact t_slot & alpha_q15) ----
Sched6Slot:  dw 0, 1, 3, 4, 5, 7
Sched6Alpha: dw 5461, 6554, 8192, 10923, 16384, 0
Sched4Slot:  dw 0, 2, 4, 6
Sched4Alpha: dw 8192, 10923, 16384, 0

; ---- Constant Strings & 12-Color HDMA HUD Palette (CGRAM 4..15) ----
ZeroWord:
    dw $0000
HudHdmaPal:
    dw $1C83                 ;  4: Dark Slate Panel Surface
    dw $0C21                 ;  5: Deep Shadow / Recessed Well
    dw $2CE6                 ;  6: Brushed Gunmetal Mid-Dark
    dw $6AB2                 ;  7: Silver-Blue Bevel Highlight
    dw $4365                 ;  8: Emerald Green (A button, READY LED/bar, AUTO)
    dw $25C2                 ;  9: Deep Emerald Shadow
    dw $7EE7                 ; 10: Sky-Blue Cyan (X button, active pulse, 4STP)
    dw $5563                 ; 11: Deep Cobalt Shadow
    dw $2D5E                 ; 12: Coral-Red (cat nose)
    dw $75D2                 ; 13: SNES Lavender-Purple (L/R, ST pill)
    dw $0DF6                 ; 14: Warm Copper / Gold Shadow
    dw $7337                 ; 15: Ice-Silver Secondary Text

HudBrandA:   db "SUPER FX2", 0
HudBrandB:   db "PERSIAN DIFFUSER", 0
HudCoatLbl:  db "COAT:", 0
HudSeedLbl:  db "SEED:", 0
CoatNameTbl:
    db "ANY PERSIAN " ; 0
    db "WHITE/CREAM " ; 1
    db "GINGER/GOLD " ; 2
    db "SILVER/GRAY " ; 3
    db "BLACK/SMOKE " ; 4
    db "CALICO/TABBY" ; 5
HudStNoise:  db "NOISE  ", 0
HudStReady:  db "READY  ", 0
HudCtrlNew:  db "NEW ", 0
HudCtrlCoat: db "COAT ", 0
HudCtrlSeed: db "SEED ", 0
HudCtrlStep: db "STEP ", 0
HudCtrlAuto: db "AUTO", 0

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
    ; R ($0010) or SELECT ($2000): coat = (coat + 1) % 6
    lda !JOY_NEW : and #$2010
    beq .nj_lb
    lda !PEND_COAT : inc a
    cmp #$0006 : bcc .nj_sc
    lda #$0000
.nj_sc:
    sta !PEND_COAT
    lda #$0001 : sta !RESTART_REQ
.nj_lb:
    ; L ($0020): coat = (coat - 1) % 6
    lda !JOY_NEW : and #$0020
    beq .nj_x
    lda !PEND_COAT
    bne .nj_dc
    lda #$0006
.nj_dc:
    dec a
    sta !PEND_COAT
    lda #$0001 : sta !RESTART_REQ
.nj_x:
    ; X ($0040): toggle 6-STEP HQ (0) vs 4-STEP FAST (1) and restart!
    lda !JOY_NEW : and #$0040
    beq .nj_st
    lda !PEND_FAST : eor #$0001 : sta !PEND_FAST
    lda #$0001 : sta !RESTART_REQ
.nj_st:
    ; START ($1000): toggle AUTO gallery mode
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

; Include 4bpp HUD font + 1993 SuperFX chrome & pills (8192 B) in Bank $00
HudFontData:
    incbin "../out/hud_font.bin"

; ============================================================================
; Bank $01: SuperFX GSU-2 Multi-Step 64x64 Rectified Flow U-Net ($01:8000..)
; ============================================================================
incsrc "gsu_diff.asm"

; Pad code base to exact 64 KB ($01:FFFF); Bank $41 + weights patched by build.py!
org $01FFFF
    db $00
