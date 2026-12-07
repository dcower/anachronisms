; ============================================================================
; SUPER FX2 // RAW GSU-2 MACHINE CODE JIT (1993 SNES + SuperFX @ 21.47 MHz)
; ============================================================================
; Main CPU: Ricoh 5A22 (65C816 @ 3.58 MHz)
; Coprocessor: SuperFX GSU-2 @ 21.47 MHz (src/gsu_jit.asm)
;   Engine A: 3-layer 1.58-bit MinGRU LLM (Bank $41, 62,184 B SJIT v1) that
;             emits ACTUAL RAW 1993 SUPERFX GSU-2 MACHINE-CODE BYTES directly
;             into Cart SRAM ($70:0130..), flanked by a fixed prologue at
;             $70:0100 and native COLOR/PLOT/LOOP/RPIX/STOP epilogue!
;   Execution: ZERO bytecode VM, ZERO interpreter! The 65C816 literally sets
;             PBR = $70, R15 = $0100 (GO!) so the 21.47 MHz SuperFX fetches
;             its own AI-written machine code straight from Cart SRAM into its
;             512-byte I-cache and runs natively at 20-30 FPS in Mode 3!
; Controls:
;   A           : Compile & jump into brand-new raw GSU-2 machine code (+257)
;   L / R / SEL : Cycle prompt (PLASMA/VORTEX/TUNNEL/MOIRE/WARP/NEBULA)
;   Left / Right: Step seed -1 / +1
;   Up / Down   : Step seed +16 / -16
;   X           : Toggle live raw hex + GSU-2 disassembly HUD
;   Start       : Pause / resume animation time T
; ============================================================================

asar 1.90
lorom

; ---- WRAM Direct Page Variables ($00:0000..$00:00FF -> $7E:0000..$7E:00FF) ----
!TMP0        = $00
!TMP1        = $02
!TMP2        = $04
!TMP3        = $06
!VR_BUF_IDX  = $08      ; 0 = drawing to Buffer A ($0000), 1 = Buffer B ($3000)
!IRQ_FLAG    = $0A      ; set by V-IRQ handler (scanline 193)
!NMI_FLAG    = $0C      ; set by 60Hz NMI handler
!JOY_CUR     = $0E      ; current 16-bit joypad state

; Telemetry block ($0010..$004F — inspected by snes_runner & verify_rom.py!)
!TEL_VBLANKS = $10      ; total 60Hz VBlanks elapsed
!TEL_FRAMES  = $12      ; total native SRAM JIT frames rendered
!TEL_LASTVBL = $14      ; VBlanks taken by last JIT frame (GSU + 2-VBlank DMA)
!TEL_SEED    = $16      ; active uint16 seed (starts at 0)
!TEL_VIBE    = $18      ; active prompt vibe (0..5)
!TEL_TIME    = $1A      ; active animation time T (0, 2, 4, ...)
!TEL_LLM_VBL = $1C      ; exact VBlanks taken by Engine A LLM + raw code emit
!TEL_FPS     = $1E      ; integer FPS estimate for HUD (60 / TEL_LASTVBL)

!TEL_PROGLEN = $20      ; generated token count (10..28)
!TEL_SHADERS = $22      ; total JIT kernels generated
!TEL_STATE   = $24      ; 0 = LLM emitting machine code, 1 = native PBR=$70 JIT
!ASM_SHOW    = $26      ; 1 = live raw hex + GSU-2 disasm ON, 0 = controls bar
!PAUSED      = $28      ; 0 = playing, 1 = paused (START toggles)
!JOY_PREV    = $2A      ; previous joypad state
!JOY_NEW     = $2C      ; newly pressed buttons
!PREV_VBL    = $2E      ; VBlank snapshot at start of frame/LLM
!PEND_SEED   = $30      ; 60Hz NMI-latched target seed
!PEND_VIBE   = $32      ; 60Hz NMI-latched target vibe
!REGEN_REQ   = $34      ; 1 = user changed vibe/seed, regenerate immediately!
!HUD_DIRTY   = $36      ; 1 = X/START toggled HUD, refresh rows
!LLM_CS100   = $38      ; LLM generation time in hundredths of a second
!ASM_CUR_ROW = $3A      ; current disassembly row (0..1 -> Rows 21..22)
!ASM_CUR_COL = $3C      ; current column in disassembly row (0..31)
!ASM_IDX     = $3E      ; token index 0..prog_len-1
!TEL_JITLEN  = $40      ; emitted raw GSU-2 machine code body bytes (0..162)
!ASM_DMA_PND = $42      ; 1 = !ASM_BUF rebuilt and ready for VBlank DMA!
!HEX_CNT     = $44      ; byte count for Row 20 raw hex display

!HDR_ROW_BUF = $0400    ; 64-byte (32-tile) staging buffer for Header Row 1
!TEL_ROW_BUF = $0440    ; 64-byte (32-tile) staging buffer for Telemetry Row 23
!ASM_BUF     = $0480    ; 192-byte (3 x 32 tiles) staging buffer for Rows 20..22!
!GAUGE_L_BUF = $0540    ; 16-byte (8 vertical tiles) staging buffer for Left FPS LED meter
!GAUGE_R_BUF = $0550    ; 16-byte (8 vertical tiles) staging buffer for Right JIT LED meter

; ---- SNES SuperFX LoROM Header ($00:FFB0..$00:FFFF) ----
org $00FFB0
    db "01"                  ; Maker code
    db "SJIT"                ; Game code
    db 0,0,0,0,0,0           ; Reserved
    db $00                   ; Expansion Flash size (none)
    db $06                   ; Expansion RAM size: 64 KB ($70:0000-$70:FFFF)
    db $00, $00              ; Special version, chipset subtype

org $00FFC0
    db "SUPERFX AI RAW JIT   " ; 21-byte SNES ROM header title
    db $20                   ; Slow LoROM
    db $15                   ; SuperFX + RAM + Battery
    db $07                   ; ROM size: 128 KB (patched by build.py)
    db $00                   ; Standard RAM size (0; SuperFX uses $FFBD)
    db $01                   ; USA / NTSC 60 Hz
    db $33                   ; Extended header valid
    db $00                   ; Version 1.0
    dw $0000, $FFFF          ; Checksum complement & checksum (patched by build.py)

org $00FFE4
    dw EmptyIrq, EmptyIrq, EmptyIrq, NmiHandler, EmptyIrq, IrqHandler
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

IrqHandler:
    php
    rep #$30
    pha
    sep #$20
    lda $4211                ; Acknowledge V-IRQ
    rep #$20
    lda #$0001
    sta !IRQ_FLAG
    pla
    plp
    rti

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

    ; Copy relocatable WRAM GSU runners & NMI handler to $0200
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
    lda #$01                 ; SCBR: $01 -> 160x128 FB at $70:0400
    sta $3039

    ; ---- Configure PPU Mode 3 (BG1 8bpp 160x128 JIT + BG2 4bpp HUD) ----
    lda #$03                 ; Mode 3, 8x8 tiles
    sta $2105
    lda #$70                 ; BG1 tilemap at VRAM word $7000 (32x32)
    sta $2107
    lda #$74                 ; BG2 tilemap at VRAM word $7400 (32x32)
    sta $2108
    lda #$60                 ; BG1 chr=$0000 (Buf A), BG2 chr=$6000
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

    ; Upload BG2 4bpp HUD font + chrome tiles (8192 B = 256 tiles) -> VRAM $6000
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
    ;   Outside viewport: blank tile 320 ($0140)
    ;   Centered 20x16 viewport (cols 6..25, rows 3..18 -> X=48..207, Y=24..151):
    ;   column-major tile = tx*16 + ty (matches GSU-2 HT=00 128px PLOT!)
    rep #$20
    lda #$7000
    sta $2116
    ldx #$0400
    lda #$0140               ; Tile 320 (empty/backdrop)
.bg1_clr:
    sta $2118
    dex
    bne .bg1_clr

    ldy #$0000               ; ty = 0..15
.bg1_row:
    tya
    clc : adc #$0003         ; row = 3 + ty (Y=24..151!)
    asl : asl : asl : asl : asl
    clc : adc #$0006         ; col = 6 (X=48..207!)
    adc #$7000
    sta $2116
    ldx #$0000               ; tx = 0..19
.bg1_col:
    txa
    asl : asl : asl : asl    ; tx * 16
    sta !TMP0
    tya
    clc : adc !TMP0          ; tile = tx * 16 + ty
    sta $2118
    inx
    cpx #$0014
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

    ; Initial state: vibe 0 (PLASMA), seed 0, live raw hex + GSU-2 HUD ON!
    stz !TEL_VIBE
    stz !PEND_VIBE
    stz !TEL_SEED
    stz !PEND_SEED
    stz !TEL_TIME
    stz !TEL_FRAMES
    stz !TEL_SHADERS
    stz !VR_BUF_IDX
    stz !PAUSED
    stz !TEL_JITLEN
    lda #$0001
    sta !ASM_SHOW
    sta !REGEN_REQ

    ; Draw static banner, viewport chrome, side hardware badges
    jsr DrawStaticHud

    ; Upload Vibe 0 256-color CGRAM palette from Bank $41:$4500
    jsr UploadVibePalette

    ; Enable NMI + Auto-Joypad Read ($4200 = $81) and turn screen ON so the user
    ; watches raw SuperFX machine code stream into Cart SRAM $70:0130 live!
    sep #$20
    lda #$81
    sta $4200
    jsr WaitVBlank
    sep #$20
    lda #$0F
    sta $2100

; ============================================================================
; MAIN LOOP: Emit Raw GSU-2 Machine Code -> Execute Directly at PBR=$70,$0100!
; ============================================================================
MainLoop:
    rep #$20
    lda !REGEN_REQ
    bne .start_gen
    jmp .run_jit_frame

    ; ---- ENGINE A: Emit Brand-New Raw GSU-2 Machine Code into Cart SRAM! ----
.start_gen:
    rep #$20
    stz !REGEN_REQ
    stz !TEL_STATE           ; 0 = LLM emitting machine code
    lda !PEND_VIBE
    sta !TEL_VIBE
    lda !PEND_SEED
    sta !TEL_SEED
    stz !TEL_TIME
    stz !TEL_PROGLEN
    stz !TEL_JITLEN

    ; Upload active vibe's 256-color CGRAM palette + update HUD & side gauges during VBlank
    jsr BuildHeaderRow
    jsr BuildAsmRows
    jsr BuildTelemetryRow
    jsr BuildSideGauges
    jsr WaitVBlank
    jsr UploadVibePalette
    jsr DmaHeaderRow
    jsr DmaAsmRows
    jsr DmaTelemetryRow
    jsr DmaSideGauges

    ; Snapshot VBlanks for exact Engine A LLM timing
    rep #$20
    lda !TEL_VBLANKS
    sta !PREV_VBL

    ; V_CMD = 0: Init MinGRU state + copy fixed JIT prologue to $70:0100..$70:012F
    lda #$0000
    sta $700000              ; V_CMD = 0
    lda !TEL_VIBE
    sta $700002              ; V_VIBE
    lda !TEL_SEED
    sta $700004              ; V_SEED
    jsr RunGsuCommand

    ; Autoregressive token loop: run Engine A 1 token per GSU call, emitting
    ; raw GSU-2 machine-code bytes straight into $70:0130.. and streaming BOTH
    ; raw hex bytes AND real GSU-2 disassembly + live progress gauges onto HUD!
.llm_tok_lp:
    rep #$20
    lda !REGEN_REQ
    bne .start_gen

    lda #$0001
    sta $700000              ; V_CMD = 1 (LLM step + emit raw GSU-2 bytes!)
    jsr RunGsuCommand

    rep #$20
    lda $700010              ; V_PROG_LEN
    sta !TEL_PROGLEN
    lda $700014              ; V_JIT_LEN (emitted raw GSU-2 body bytes!)
    sta !TEL_JITLEN

    ; Stream raw hex bytes, GSU-2 ASM, [GEN] progress bar & vertical LED gauge!
    jsr BuildHeaderRow
    jsr BuildAsmRows
    jsr BuildTelemetryRow
    jsr BuildSideGauges
    jsr WaitVBlank
    jsr DmaHeaderRow
    jsr DmaAsmRows
    jsr DmaTelemetryRow
    jsr DmaSideGauges

    rep #$20
    lda $700012              ; V_DONE (1 when HALT emitted + epilogue appended)
    beq .llm_tok_lp

    ; Record exact VBlanks taken by Engine A LLM & compute hundredths of a sec
    rep #$20
    lda !TEL_VBLANKS
    sec : sbc !PREV_VBL
    sta !TEL_LLM_VBL
    sta !TMP0
    asl : asl : clc : adc !TMP0 ; vbl * 5
    sta $4204
    sep #$20
    lda #$03
    sta $4206
    nop : nop : nop : nop : nop : nop : nop : nop
    rep #$20
    lda $4214
    sta !LLM_CS100

    inc !TEL_SHADERS
    lda #$0001
    sta !TEL_STATE           ; 1 = executing AI-written machine code natively!
    sta !HUD_DIRTY           ; Clear live streaming cursor from terminal on frame 0
    stz !TEL_TIME            ; First frame ALWAYS renders at exact T = 0!
    lda !TEL_VBLANKS
    sta !PREV_VBL
    lda.w #20
    sta !TEL_FPS

    ; ---- ZERO-VM EXECUTION: Jump PBR=$70, R15=$0100 Straight Into Cart SRAM! ----
.run_jit_frame:
    rep #$20
    lda !REGEN_REQ
    beq .no_regen_yet
    jmp .start_gen
.no_regen_yet:

    ; Write frame animation time T into Cart SRAM mailbox ($70:0006)
    lda !TEL_TIME
    sta $700006

    ; EXECUTE AI-WRITTEN RAW GSU-2 MACHINE CODE DIRECTLY FROM CART SRAM!
    ; Sets PBR = $70, R15 = $0100 -> 21.47 MHz GSU-2 silicon execution!
    jsr RunJitKernel

    rep #$20
    inc !TEL_FRAMES

    ; Pre-build HUD header + telemetry + live vertical LED gauges (+ ASM/HEX if dirty)
    jsr BuildHeaderRow
    jsr BuildTelemetryRow
    jsr BuildSideGauges
    rep #$20
    lda !HUD_DIRTY
    beq .no_asm_rebuild
    stz !HUD_DIRTY
    jsr BuildAsmRows
    lda #$0001
    sta !ASM_DMA_PND
.no_asm_rebuild:

    ; Tear-free 2-chunk V-IRQ DMA (2 x 10,240B at scanline 193 -> 15-20 FPS!)
    jsr DmaFramebufferAndSwap

    ; Measure exact true wall-clock VBlanks between displayed frames -> honest FPS!
    rep #$20
    lda !TEL_VBLANKS
    sec : sbc !PREV_VBL
    sta !TEL_LASTVBL
    lda !TEL_VBLANKS
    sta !PREV_VBL
    lda !TEL_LASTVBL
    cmp #$0001
    bcs .vbl_ok
    lda #$0001
.vbl_ok:
    sep #$20
    pha
    rep #$20
    lda.w #60
    sta $4204
    sep #$20
    pla
    sta $4206
    nop : nop : nop : nop : nop : nop : nop : nop
    rep #$20
    lda $4214
    sta !TEL_FPS

    ; Toggle active back-buffer index (0 <-> 1)
    rep #$20
    lda !VR_BUF_IDX
    eor #$0001
    sta !VR_BUF_IDX

    ; Advance animation time T += 2 when not paused (frame 0=T0, frame 8=T16!)
    lda !PAUSED
    bne .stay_paused
    lda !TEL_TIME
    clc : adc #$0002
    sta !TEL_TIME
.stay_paused:
    jmp MainLoop

; ============================================================================
; RunGsuCommand: Launch ROM Engine A / Emitter at PBR = $01, R15 = $8000
; ============================================================================
RunGsuCommand:
    sep #$20
    lda #$01 : sta $3039     ; SCBR = $01 ($70:0400)
    lda #$A0 : sta $3037     ; CFGR = $A0 (fast mult, IRQ masked)
    lda #$01 : sta $3038     ; CLSR = $01 (21.47 MHz)
    lda #$01 : sta $3034     ; PBR = $01 (ROM Engine A)
    lda #$1B : sta $303A     ; SCMR: RON=1, RAN=1, HT=00, MD=11
    jsr WramRunGsuDest
    rts

; ============================================================================
; RunJitKernel: Launch AI-WRITTEN RAW MACHINE CODE at PBR = $70, R15 = $0100!!
; ============================================================================
RunJitKernel:
    sep #$20
    lda #$01 : sta $3039     ; SCBR = $01 ($70:0400)
    lda #$A0 : sta $3037     ; CFGR = $A0 (fast mult, IRQ masked)
    lda #$01 : sta $3038     ; CLSR = $01 (21.47 MHz)
    lda #$70 : sta $3034     ; PBR = $70 (CART SRAM — AI MACHINE CODE!!)
    lda #$1B : sta $303A     ; SCMR: RON=1, RAN=1, HT=00, MD=11
    jsr WramRunJitDest       ; Writes R15 = $0100 -> GO!!
    rts

; ============================================================================
; DmaFramebufferAndSwap: Blazing 2-Chunk V-IRQ DMA ($2800 + $2800 = 20,480B)
; at scanline 193 (69 blanked scanlines = 11,419B headroom -> 20-30 FPS!)
; ============================================================================
DmaFramebufferAndSwap:
    rep #$20
    lda !VR_BUF_IDX
    bne .dst_b
    lda #$0000
    bra .have_dst
.dst_b:
    lda #$3000
.have_dst:
    sta !TMP0

    ; ---- Chunk 1: 10,240 bytes ($70:0400 -> VRAM TMP0) + 32B Side LED Gauges ----
    jsr WaitLine193Blank
    sep #$20 : lda #$80 : sta $2115
    rep #$20
    lda !TMP0 : sta $2116
    lda #$1801 : sta $4300
    lda #$0400 : sta $4302
    lda #$2800 : sta $4305
    sep #$20 : lda #$70 : sta $4304 : lda #$01 : sta $420B
    jsr DmaSideGauges
    sep #$20
    lda #$0F : sta $2100

    ; ---- Chunk 2: 10,240 bytes ($70:2C00 -> VRAM TMP0 + $1400) + Swap + HUD ----
    jsr WaitLine193Blank
    sep #$20 : lda #$80 : sta $2115
    rep #$20
    lda !TMP0 : clc : adc #$1400 : sta $2116
    lda #$1801 : sta $4300
    lda #$2C00 : sta $4302
    lda #$2800 : sta $4305
    sep #$20 : lda #$70 : sta $4304 : lda #$01 : sta $420B

    ; Atomic BG1 display buffer flip while blanked (completes BEFORE scanline 0!)
    lda !VR_BUF_IDX
    bne .show_b
    lda #$60                 ; BG1=$0000, BG2=$6000
    bra .set_bg12
.show_b:
    lda #$63                 ; BG1=$3000, BG2=$6000
.set_bg12:
    sta $210B

    ; Update Header Row 1 + Telemetry Row 23 (+ Raw Hex/ASM Rows 20..22 if dirty)
    jsr DmaHeaderRow
    jsr DmaTelemetryRow
    rep #$20
    lda !ASM_DMA_PND
    beq .no_asm_dma
    stz !ASM_DMA_PND
    jsr DmaAsmRows
.no_asm_dma:
    sep #$20
    lda #$0F
    sta $2100
    rts

WaitLine193Blank:
    rep #$20
    stz !IRQ_FLAG
    lda.w #193
    sta $4209
    sep #$20
    lda $4211
    lda #$A1                 ; NMI + V-IRQ + Auto-Joy
    sta $4200
    cli
.wait_irq:
    wai
    rep #$20
    lda !IRQ_FLAG
    beq .wait_irq
    sep #$20
    lda #$80                 ; Forced blank ON at scanline 193 (below Row 23!)
    sta $2100
    lda #$81                 ; Disable V-IRQ
    sta $4200
    sei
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
; UploadVibePalette: DMA 512B (256 BGR555 colors) for !TEL_VIBE from $41:$4500
; ============================================================================
UploadVibePalette:
    sep #$20
    stz $2121
    rep #$20
    lda !TEL_VIBE
    xba                      ; vibe * 256
    asl                      ; vibe * 512
    clc : adc #$4500         ; SJIT v1 OFF_PALETTES = $4500
    sta $4302
    lda #$2200
    sta $4300
    lda.w #512
    sta $4305
    sep #$20
    lda #$41                 ; Bank $41 (SJIT v1 binary)
    sta $4304
    lda #$01
    sta $420B
    rts

; ============================================================================
; DrawStaticHud: Retail 1993 SuperFX Title Bar, Beveled CRT Frame & Side
;                Vertical LED Gauge Housings
; ============================================================================
DrawStaticHud:
    rep #$30

    ; ---- Row 0: Hardware Title Bar (Col 0 kept pure backdrop!) ----
    lda #$7400+0*32+1
    sta $2116
    lda #$20C9               ; tile $C9: SuperFX Lightning-Silicon emblem
    sta $2118
    lda #$2000               ; space
    sta $2118
    ldx #HudTitleStr         ; "RAW GSU-2 JIT" (cols 3..15, crisp white)
    lda #$2000
    jsr WriteRomStrVram
    lda #$7400+0*32+18
    sta $2116
    lda #$20D0               ; subtle vertical divider
    sta $2118
    lda #$7400+0*32+20
    sta $2116
    ldx #HudTagStr           ; "ZERO-VM GSU" (cols 20..30, cool steel slate)
    lda #$2080
    jsr WriteRomStrVram

    ; ---- Row 2: Top Beveled CRT Bezel (cols 5..26, bolted gold corner clasps!) ----
    lda #$7400+2*32+5
    sta $2116
    lda #$20C4               ; col 5: TL gold corner clasp
    sta $2118
    lda #$20C5               ; col 6: TL clasp extension
    sta $2118
    ldx.w #7
    lda #$20C0               ; cols 7..13: beveled CRT top rail
.top_r1:
    sta $2118
    dex : bne .top_r1
    ldx.w #4
    lda #$20C1               ; cols 14..17: subtle gold center pinstripe
.top_rc:
    sta $2118
    dex : bne .top_rc
    ldx.w #7
    lda #$20C0               ; cols 18..24: beveled CRT top rail
.top_r2:
    sta $2118
    dex : bne .top_r2
    lda #$60C5               ; col 25: H-flip TR clasp extension
    sta $2118
    lda #$60C4               ; col 26: H-flip TR gold corner clasp
    sta $2118

    ; ---- Rows 3..18: Left & Right Beveled CRT Rails (col 5 & col 26) ----
    ldy #$0000               ; ty = 0..15
.side_r:
    cpy #$0000
    beq .sr_top
    cpy #$000F
    beq .sr_bot
    cpy #$0007
    beq .sr_mid
    cpy #$0008
    beq .sr_mid
    lda #$20C2               ; standard left CRT rail
    bra .sr_wr
.sr_top:
    lda #$20C6               ; top clasp vertical extension
    bra .sr_wr
.sr_bot:
    lda #$A0C6               ; V-flipped bottom clasp vertical extension
    bra .sr_wr
.sr_mid:
    lda #$20C3               ; subtle mid-bezel rivet accent
.sr_wr:
    sta !TMP1
    tya : clc : adc #$0003
    asl : asl : asl : asl : asl
    sta !TMP2
    clc : adc #$7400+5
    sta $2116
    lda !TMP1
    sta $2118                ; col 5 (left rail)
    lda !TMP2
    clc : adc #$7400+26
    sta $2116
    lda !TMP1
    ora #$4000               ; H-flip for col 26 (right rail)
    sta $2118
    iny
    cpy #$0010
    bne .side_r

    ; ---- Row 19: Bottom Beveled CRT Bezel (exact V-flip of Row 2!) ----
    lda #$7400+19*32+5
    sta $2116
    lda #$A0C4               ; col 5: V-flip BL gold corner clasp
    sta $2118
    lda #$A0C5               ; col 6: V-flip BL clasp extension
    sta $2118
    ldx.w #7
    lda #$A0C0               ; cols 7..13: V-flip CRT bottom rail
.bot_r1:
    sta $2118
    dex : bne .bot_r1
    ldx.w #4
    lda #$A0C1               ; cols 14..17: V-flip gold center pinstripe
.bot_rc:
    sta $2118
    dex : bne .bot_rc
    ldx.w #7
    lda #$A0C0               ; cols 18..24: V-flip CRT bottom rail
.bot_r2:
    sta $2118
    dex : bne .bot_r2
    lda #$E0C5               ; col 25: HV-flip BR clasp extension
    sta $2118
    lda #$E0C4               ; col 26: HV-flip BR gold corner clasp
    sta $2118

    ; ---- Side Vertical LED Gauge Static Labels & Caps (clean, zero filler text!) ----
    ; Left FPS meter: Row 5 cols 1..3 "FPS", Row 6 col 2 top cap, Row 15 col 2 bot cap
    lda #$7400+5*32+1  : sta $2116 : ldx #HudFpsLbl : lda #$2080 : jsr WriteRomStrVram
    lda #$7400+6*32+2  : sta $2116 : lda #$20DC : sta $2118
    lda #$7400+15*32+2 : sta $2116 : lda #$A0DC : sta $2118

    ; Right JIT meter: Row 5 cols 28..30 "JIT", Row 6 col 29 top cap, Row 15 col 29 bot cap
    lda #$7400+5*32+28  : sta $2116 : ldx #HudJitLbl : lda #$2080 : jsr WriteRomStrVram
    lda #$7400+6*32+29  : sta $2116 : lda #$20DC : sta $2118
    lda #$7400+15*32+29 : sta $2116 : lda #$A0DC : sta $2118
    rts

WriteRomStrVram:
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
; BuildHeaderRow: Row 1 -> "( PLASMA )  SD:0000    > 20 FPS" / "GEN [====  ]"
; ============================================================================
BuildHeaderRow:
    rep #$30
    ldx #$0000
    lda #$2000
.clr_h:
    sta !HDR_ROW_BUF,x
    inx : inx
    cpx.w #64
    bne .clr_h

    ; Col 1..9: Highlighted Rounded Vibe Pill (symmetric capL + vibe + capR!)
    lda #$20CA
    sta !HDR_ROW_BUF+2       ; col 1: gold rounded pill left cap
    lda !TEL_VIBE
    asl : asl : asl          ; vibe * 8
    clc : adc #VibeNameTbl
    tax
    ldy.w #(!HDR_ROW_BUF+4)  ; cols 2..
    lda #$2040               ; warm gold
    jsr CopyStrBuf           ; Y now points right after vibe name!
    lda #$60CA
    sta $0000,y              ; H-flipped gold rounded pill right cap!

    ; Col 11..17: Clean Seed Badge ("SD:0000")
    ldx #HudSdLbl : ldy.w #(!HDR_ROW_BUF+22) : lda #$2080 : jsr CopyStrBuf
    lda !TEL_SEED
    ldy.w #(!HDR_ROW_BUF+28)
    ldx.w #1000 : jsr WriteDigit
    ldx.w #100  : jsr WriteDigit
    ldx.w #10   : jsr WriteDigit
    clc : adc.w #('0'-$20) : ora #$2000 : sta $0000,y

    ; Col 20..30: Animated [GEN] Progress Bar if TEL_STATE==0, else live FPS readout
    lda !TEL_STATE
    bne .hdr_fps

    ; Streaming raw GSU-2 machine code: "GEN" (cols 20..22) + 7-tile bar (cols 24..30)
    ldx #HudGenLbl : ldy.w #(!HDR_ROW_BUF+40) : lda #$2040 : jsr CopyStrBuf
    lda !TEL_PROGLEN         ; 0..28 -> filled = 0..7
    beq .pbar_got
    lsr : lsr                ; 0..7
    inc a                    ; 1..8
    cmp.w #8
    bcc .pbar_got
    lda.w #7
.pbar_got:
    sta !TMP2                ; filled count (0..7)
    ldx #$0000               ; k = 0..6
    ldy.w #(!HDR_ROW_BUF+48) ; col 24
.pbar_lp:
    cpx #$0000
    bne .pb_chk_end
    lda !TMP2
    bne .pb_l_full
    lda #$20D7               ; left empty cap
    bra .pb_store
.pb_l_full:
    lda #$20D8               ; left filled cap
    bra .pb_store
.pb_chk_end:
    cpx.w #6
    bne .pb_mid
    lda !TMP2
    cmp.w #7
    bcs .pb_r_full
    lda #$60D7               ; H-flip right empty cap
    bra .pb_store
.pb_r_full:
    lda #$60D8               ; H-flip right filled cap
    bra .pb_store
.pb_mid:
    txa
    cmp !TMP2
    bcs .pb_empty
    inc a
    cmp !TMP2
    beq .pb_head
    lda #$20D5               ; filled gold track
    bra .pb_store
.pb_head:
    lda #$20D6               ; bright white+gold active head
    bra .pb_store
.pb_empty:
    lda #$20D4               ; empty recessed track
.pb_store:
    sta $0000,y
    iny : iny
    inx
    cpx.w #7
    bne .pbar_lp
    rts

.hdr_fps:
    ; Native PBR=$70 executing: play/pause icon (col 23) + "XX FPS" (cols 25..30)
    lda !PAUSED
    bne .hdr_pau_ic
    lda #$20CC               ; gold play triangle
    bra .hdr_ic_st
.hdr_pau_ic:
    lda #$20CD               ; slate pause bars
.hdr_ic_st:
    sta !HDR_ROW_BUF+46      ; col 23
    lda !TEL_FPS
    ldy.w #(!HDR_ROW_BUF+50) ; cols 25..26
    ldx.w #10 : jsr WriteDigit
    clc : adc.w #('0'-$20) : ora #$2000 : sta $0000,y : iny : iny
    iny : iny                ; col 27 space -> cols 28..30 "FPS"
    ldx #HudFpsLbl : lda #$2040 : jsr CopyStrBuf
    rts

DmaHeaderRow:
    sep #$20 : lda #$80 : sta $2115
    rep #$20 : lda #$7400+1*32 : sta $2116
    lda.w #!HDR_ROW_BUF : sta $4302
    jmp DmaRowBufCommon

; ============================================================================
; BuildSideGauges / DmaSideGauges: Live Vertical FPS (Col 2) & JIT (Col 29) LEDs
; ============================================================================
BuildSideGauges:
    rep #$30
    ; Left LED gauge (FPS, 0..24 scale): 0 while generating, else clamp(1..8, 3*FPS/8)
    lda !TEL_STATE
    beq .gl_zero
    lda !TEL_FPS
    sta !TMP1
    asl                      ; 2*FPS
    clc : adc !TMP1          ; 3*FPS
    lsr : lsr : lsr          ; 3*FPS/8 (15 FPS -> 5, 20 FPS -> 7, 22+ -> 8)
    bne .gl_min_ok
    lda #$0001
.gl_min_ok:
    cmp.w #9
    bcc .gl_ready
    lda.w #8
    bra .gl_ready
.gl_zero:
    lda #$0000
.gl_ready:
    ldy.w #!GAUGE_L_BUF
    jsr FillVerticalGauge

    ; Right LED gauge (JIT token/code progress): TEL_PROGLEN / 3 clamped 1..8
    lda !TEL_PROGLEN
    beq .gr_ready
    sta $4204
    sep #$20
    lda #$03
    sta $4206
    nop : nop : nop : nop : nop : nop : nop : nop
    rep #$20
    lda $4214
    bne .gr_min_ok
    lda #$0001
.gr_min_ok:
    cmp.w #9
    bcc .gr_ready
    lda.w #8
.gr_ready:
    ldy.w #!GAUGE_R_BUF
    jsr FillVerticalGauge
    rts

; Input: A = lit segments (0..8), Y = 16-byte destination buffer (top->bottom)
FillVerticalGauge:
    sta !TMP0
    ldx.w #8                 ; h = 8 (top) down to 1 (bottom)
.vg_lp:
    txa
    cmp !TMP0
    beq .vg_peak
    bcc .vg_lit
    lda #$20DD               ; empty recessed LED cell
    bra .vg_st
.vg_peak:
    lda #$20DF               ; bright white-hot peak LED
    bra .vg_st
.vg_lit:
    lda #$20DE               ; glowing warm gold LED
.vg_st:
    sta $0000,y
    iny : iny
    dex
    bne .vg_lp
    rts

DmaSideGauges:
    ; Use PPU VRAM increment +32 words ($2115=$81) to DMA vertical columns in 1 shot!
    sep #$20 : lda #$81 : sta $2115
    rep #$20 : lda #$7400+7*32+2 : sta $2116
    lda #$1801 : sta $4300
    lda.w #!GAUGE_L_BUF : sta $4302
    lda.w #16 : sta $4305
    sep #$20 : lda #$00 : sta $4304 : lda #$01 : sta $420B

    rep #$20 : lda #$7400+7*32+29 : sta $2116
    lda.w #!GAUGE_R_BUF : sta $4302
    lda.w #16 : sta $4305
    sep #$20 : lda #$00 : sta $4304 : lda #$01 : sta $420B
    lda #$80 : sta $2115     ; restore +1 word increment!
    rts

; ============================================================================
; BuildTelemetryRow: Row 23 -> " LLM:2.33S 039B T:0016  (>JIT)  "
; ============================================================================
BuildTelemetryRow:
    rep #$30
    ldx #$0000
    lda #$2000
.clr_t:
    sta !TEL_ROW_BUF,x
    inx : inx
    cpx.w #64
    bne .clr_t

    ; Col 1..9: "LLM:X.XXS" (slate + white + gold S)
    ldx #HudLlmLbl : ldy.w #(!TEL_ROW_BUF+2) : lda #$2080 : jsr CopyStrBuf
    lda !LLM_CS100
    ldy.w #(!TEL_ROW_BUF+10)
    ldx.w #100 : jsr WriteDigit
    pha
    lda.w #('.'-$20)|$2000 : sta $0000,y : iny : iny
    pla
    ldx.w #10 : jsr WriteDigit
    clc : adc.w #('0'-$20) : ora #$2000 : sta $0000,y : iny : iny
    lda.w #('S'-$20)|$2040 : sta $0000,y

    ; Col 11..14: 3-digit emitted raw GSU-2 machine code bytes + "B" (white+gold)
    lda !TEL_JITLEN
    ldy.w #(!TEL_ROW_BUF+22)
    ldx.w #100 : jsr WriteDigit
    ldx.w #10  : jsr WriteDigit
    clc : adc.w #('0'-$20) : ora #$2000 : sta $0000,y : iny : iny
    lda.w #('B'-$20)|$2040 : sta $0000,y

    ; Col 16..21: "T:XXXX" (slate + white)
    ldx #HudTLbl : ldy.w #(!TEL_ROW_BUF+32) : lda #$2080 : jsr CopyStrBuf
    lda !TEL_TIME
    ldy.w #(!TEL_ROW_BUF+36)
    ldx.w #1000 : jsr WriteDigit
    ldx.w #100  : jsr WriteDigit
    ldx.w #10   : jsr WriteDigit
    clc : adc.w #('0'-$20) : ora #$2000 : sta $0000,y

    ; Col 25..30: Rounded Status Pill ((>JIT) / (#GEN) / (||PAU))
    lda !TEL_STATE
    bne .tm_not_gen
    lda #$20CA : sta !TEL_ROW_BUF+50
    lda #$20CE : sta !TEL_ROW_BUF+52
    ldx #HudGenLbl : ldy.w #(!TEL_ROW_BUF+54) : lda #$2040 : jsr CopyStrBuf
    lda #$60CA : sta !TEL_ROW_BUF+60
    rts
.tm_not_gen:
    lda !PAUSED
    bne .tm_pau
    lda #$20CA : sta !TEL_ROW_BUF+50
    lda #$20CC : sta !TEL_ROW_BUF+52
    ldx #HudJitLbl : ldy.w #(!TEL_ROW_BUF+54) : lda #$2040 : jsr CopyStrBuf
    lda #$60CA : sta !TEL_ROW_BUF+60
    rts
.tm_pau:
    lda #$20CB : sta !TEL_ROW_BUF+50
    lda #$20CD : sta !TEL_ROW_BUF+52
    ldx #HudPauLbl : ldy.w #(!TEL_ROW_BUF+54) : lda #$2080 : jsr CopyStrBuf
    lda #$60CB : sta !TEL_ROW_BUF+60
    rts

DmaTelemetryRow:
    sep #$20 : lda #$80 : sta $2115
    rep #$20 : lda #$7400+23*32 : sta $2116
    lda.w #!TEL_ROW_BUF : sta $4302
DmaRowBufCommon:
    lda #$1801 : sta $4300
    lda.w #64 : sta $4305
    sep #$20 : lda #$00 : sta $4304
    lda #$01 : sta $420B
    rts

; ============================================================================
; BuildAsmRows: Framed Raw GSU-2 Monitor Dock (Rows 20..22, Cols 0..31)!
; ============================================================================
; When !ASM_SHOW == 1 (default):
;   Cols 0 & 31: Cornered cyberdeck terminal brackets
;   Row 20: "$70:0130: 21 10 50 53 9E 1E 59" (ACTUAL raw SRAM machine code!)
;   Row 21: "GSU> MV0,1 ADD R0 ADD R3 SIN"   (real GSU-2 disassembly!)
;   Row 22: "MV7,0 XOR R1 MUL R7 STOP"       (+ live streaming cursor!)
; When !ASM_SHOW == 0 (toggled via X):
;   Framed Iconified SNES Button-Cap Controls Dock!
; ============================================================================
BuildAsmRows:
    rep #$30
    ldx #$0000
    lda #$2000
.clr_a:
    sta !ASM_BUF,x
    inx : inx
    cpx.w #192
    bne .clr_a

    ; Always frame the bottom dock with sleek terminal brackets (Cols 0 & 31)
    lda #$20E4 : sta !ASM_BUF+0         ; Row 20 Col 0:  TL corner bracket
    lda #$60E4 : sta !ASM_BUF+62        ; Row 20 Col 31: TR corner bracket
    lda #$20E5 : sta !ASM_BUF+64        ; Row 21 Col 0:  Mid-L rail
    lda #$60E5 : sta !ASM_BUF+126       ; Row 21 Col 31: Mid-R rail
    lda #$A0E4 : sta !ASM_BUF+128       ; Row 22 Col 0:  BL corner bracket
    lda #$E0E4 : sta !ASM_BUF+190       ; Row 22 Col 31: BR corner bracket

    lda !ASM_SHOW
    beq .do_ctrl_panel
    jmp .do_hex_and_asm
.do_ctrl_panel:

    ; ---- HUD OFF (X toggled) -> Framed Iconified SNES Controls Panel! ----
    ; Row 20 (centered): "SNES CONTROLS" (cols 9..21, gold)
    ldx #HudCtrlHdr : ldy.w #(!ASM_BUF+18) : lda #$2040 : jsr CopyStrBuf

    ; Row 21 (cols 1..30): Iconified SNES Button-Cap Strip!
    ldy.w #(!ASM_BUF+64+2)
    lda #$20EA : sta $0000,y : iny : iny  ; (A) gold keycap
    ldx #HudCtrlJit  : lda #$2080 : jsr CopyStrBuf ; "JIT "
    lda #$20EC : sta $0000,y : iny : iny  ; (L) keycap
    lda #$20ED : sta $0000,y : iny : iny  ; (R) keycap
    ldx #HudCtrlVibe : lda #$2080 : jsr CopyStrBuf ; "VIBE "
    lda #$20EE : sta $0000,y : iny : iny  ; (+) SNES D-pad
    ldx #HudCtrlSeed : lda #$2080 : jsr CopyStrBuf ; "SEED "
    lda #$20EB : sta $0000,y : iny : iny  ; (X) keycap
    ldx #HudCtrlAsm  : lda #$2080 : jsr CopyStrBuf ; "ASM "
    lda #$20EF : sta $0000,y : iny : iny  ; (S
    lda #$20F0 : sta $0000,y : iny : iny  ; T)
    ldx #HudCtrlPau  : lda #$2080 : jsr CopyStrBuf ; "PAUSE"

    ; Row 22 (cols 2..30): subtle hint
    ldx #HudCtrlHint : ldy.w #(!ASM_BUF+128+4) : lda #$2080 : jsr CopyStrBuf
    rts

.do_hex_and_asm:
    ; ---- Row 20: "$70:0130" (gold) + ":" (slate) + up to 7 raw SRAM bytes! ----
    ldx #HudSramAddrStr      ; "$70:0130" (8 chars)
    ldy.w #(!ASM_BUF+2)      ; cols 1..8
    lda #$2040               ; gold
    jsr CopyStrBuf
    lda.w #(':'-$20)|$2080   ; col 9: slate colon
    sta !ASM_BUF+18

    ; Print min(TEL_JITLEN, 7) raw hex bytes directly from Cart SRAM $70:0130+i!
    lda !TEL_JITLEN
    cmp.w #7
    bcc .hx_ok
    lda.w #7
.hx_ok:
    sta !HEX_CNT
    ldx #$0000
    ldy.w #(!ASM_BUF+22)     ; col 11 (after "$70:0130: ")
.hx_lp:
    cpx !HEX_CNT
    bcs .do_disasm
    sep #$20
    lda $700130,x            ; READ ACTUAL RAW GSU-2 MACHINE CODE BYTE FROM SRAM!
    pha
    lsr : lsr : lsr : lsr
    jsr .put_nibble
    pla
    and #$0F
    jsr .put_nibble
    rep #$20
    iny : iny                ; 1 space between raw hex bytes
    inx
    bra .hx_lp

.put_nibble:
    cmp #$0A
    bcc .nib_d
    clc : adc #('A'-10-$20)
    bra .nib_wr
.nib_d:
    clc : adc #('0'-$20)
.nib_wr:
    rep #$20
    and #$003F
    ora #$2000               ; white
    sta $0000,y
    iny : iny
    sep #$20
    rts

    ; ---- Rows 21..22: Real GSU-2 Assembly Disassembly from TOK_BUF ($70:0060) ----
.do_disasm:
    rep #$30
    ; Row 21 prompt badge at cols 1..4: "GSU" (gold) + crisp chevron (>)
    lda.w #('G'-$20)|$2040 : sta !ASM_BUF+66
    lda.w #('S'-$20)|$2040 : sta !ASM_BUF+68
    lda.w #('U'-$20)|$2040 : sta !ASM_BUF+70
    lda #$20CF             : sta !ASM_BUF+72

    stz !ASM_CUR_ROW         ; row 0..1 (mapped to Rows 21..22)
    lda #$0006
    sta !ASM_CUR_COL         ; start at col 6 on Row 21
    stz !ASM_IDX

.op_lp:
    rep #$30
    lda !ASM_IDX
    cmp !TEL_PROGLEN
    bcc .have_op
    ; If LLM is actively streaming raw GSU-2 opcodes, draw live cursor block!
    lda !TEL_STATE
    bne .asm_done
    lda !ASM_CUR_COL
    cmp.w #31
    bcc .cur_ok
    inc !ASM_CUR_ROW
    lda !ASM_CUR_ROW
    cmp.w #2
    bcs .asm_done
    lda #$0001
    sta !ASM_CUR_COL
.cur_ok:
    lda !ASM_CUR_ROW
    inc a
    asl : asl : asl : asl : asl
    clc : adc !ASM_CUR_COL
    asl
    tay
    lda #$20CE               ; glowing gold+white cursor block
    sta !ASM_BUF,y
.asm_done:
    rts
.have_op:
    tax
    sep #$20
    lda $700060,x            ; TOK_BUF[idx] (0..39)
    rep #$20
    and #$003F
    cmp.w #40
    bcc .tok_ok
    lda.w #39
.tok_ok:
    sta !TMP2                ; token id 0..39

    ; Lookup real GSU-2 mnemonic in GsuAsmTbl[tok * 8] = (len, 7 ASCII chars)
    asl : asl : asl          ; tok * 8
    clc : adc #GsuAsmTbl
    tax
    sep #$20
    lda $0000,x              ; mnemonic length (3..7)
    rep #$20
    and #$00FF
    sta !TMP0                ; word_len
    inx                      ; X -> first char

    ; Wrap to Row 22 if ASM_CUR_COL + word_len > 30 (keep Col 31 right rail!)
    lda !ASM_CUR_COL
    clc : adc !TMP0
    cmp.w #31
    bcc .fit_ok
    inc !ASM_CUR_ROW
    lda !ASM_CUR_ROW
    cmp.w #2
    bcc .wrap_ok
    rts                      ; both Rows 21..22 full
.wrap_ok:
    lda #$0001
    sta !ASM_CUR_COL
.fit_ok:
    ; Byte offset Y = ((ASM_CUR_ROW + 1) * 32 + ASM_CUR_COL) * 2
    lda !ASM_CUR_ROW
    inc a
    asl : asl : asl : asl : asl
    clc : adc !ASM_CUR_COL
    asl
    tay

    ; Color: LUT/Trig/STOP in gold ($2040), ALU/Register ops in white ($2000)
    lda !TMP2
    cmp.w #5
    bcc .use_white
    cmp.w #8
    bcc .use_gold            ; 5..7 = GETB RAD/ANG/RINV
    cmp.w #35
    bcc .use_white
    cmp.w #37
    bcc .use_gold            ; 35..36 = SIN/COS (GETBS)
    cmp.w #39
    beq .use_gold            ; 39 = STOP
.use_white:
    lda #$2000
    bra .set_col
.use_gold:
    lda #$2040
.set_col:
    sta !TMP1

.ch_lp:
    sep #$20
    lda $0000,x
    sec : sbc #$20
    rep #$20
    and #$003F
    ora !TMP1
    sta !ASM_BUF,y
    inx
    iny : iny
    inc !ASM_CUR_COL
    dec !TMP0
    bne .ch_lp

    inc !ASM_CUR_COL         ; 1-space separator
    inc !ASM_IDX
    jmp .op_lp

DmaAsmRows:
    sep #$20 : lda #$80 : sta $2115
    rep #$20 : lda #$7400+20*32 : sta $2116 ; Rows 20..22 (3 rows = 192 bytes!)
    lda #$1801 : sta $4300
    lda.w #!ASM_BUF : sta $4302
    lda.w #192 : sta $4305
    sep #$20 : lda #$00 : sta $4304
    lda #$01 : sta $420B
    rts

; ---- Helper: Copy null-terminated string at X into $0000,y with attr A ----
CopyStrBuf:
    sta !TMP0
.cb_lp:
    sep #$20 : lda $0000,x : beq .cb_done
    sec : sbc #$20 : rep #$20 : and #$003F : ora !TMP0
    sta $0000,y : inx : iny : iny : bra .cb_lp
.cb_done:
    rep #$20
    rts

WriteDigit:
    stx !TMP1
    ldx #$0000
.wd_lp:
    cmp !TMP1 : bcc .wd_done
    sec : sbc !TMP1 : inx : bra .wd_lp
.wd_done:
    pha : txa : clc : adc.w #('0'-$20) : ora #$2000
    sta $0000,y : iny : iny : pla
    rts

; ---- Constant Strings & Real GSU-2 Disassembly Table ----
ZeroWord:
    dw $0000
HudTitleStr:    db "RAW GSU-2 JIT", 0
HudTagStr:      db "ZERO-VM GSU", 0
HudSdLbl:       db "SD:", 0
HudGenLbl:      db "GEN", 0
HudJitLbl:      db "JIT", 0
HudPauLbl:      db "PAU", 0
HudFpsLbl:      db "FPS", 0
HudLlmLbl:      db "LLM:", 0
HudTLbl:        db "T:", 0
HudSramAddrStr: db "$70:0130", 0
HudCtrlHdr:     db "SNES CONTROLS", 0
HudCtrlJit:     db "JIT ", 0
HudCtrlVibe:    db "VIBE ", 0
HudCtrlSeed:    db "SEED ", 0
HudCtrlAsm:     db "ASM ", 0
HudCtrlPau:     db "PAUSE", 0
HudCtrlHint:    db "PRESS X FOR LIVE GSU-2 HEX", 0

; 6 Prompt names (8 bytes each, null-terminated right after name for tight symmetric pill!)
VibeNameTbl:
    db "PLASMA", 0, 0  ; 0
    db "VORTEX", 0, 0  ; 1
    db "TUNNEL", 0, 0  ; 2
    db "MOIRE", 0, 0, 0 ; 3
    db "WARP", 0, 0, 0, 0 ; 4
    db "NEBULA", 0, 0  ; 5

; 40-Token Real SuperFX GSU-2 Disassembly Table (8 bytes each: len, 7 chars)
GsuAsmTbl:
    db 5, "MV0,1  " ; 0:  MOVE R0,R1 (21 10)
    db 5, "MV0,2  " ; 1:  MOVE R0,R2 (22 10)
    db 5, "MV0,3  " ; 2:  MOVE R0,R3 (23 10)
    db 5, "MV0,4  " ; 3:  MOVE R0,R4 (24 10)
    db 5, "MV0,5  " ; 4:  MOVE R0,R5 (25 10)
    db 7, "GETB RD" ; 5:  IWT R0,#$0700;TO R14;ADD R11;GETB
    db 7, "GETB AN" ; 6:  IWT R0,#$1B00;TO R14;ADD R11;GETB
    db 7, "GETB RI" ; 7:  IWT R0,#$2F00;TO R14;ADD R11;GETB
    db 5, "MV7,0  " ; 8:  MOVE R7,R0 (20 17)
    db 5, "MV8,0  " ; 9:  MOVE R8,R0 (20 18)
    db 5, "MV0,7  " ; 10: MOVE R0,R7 (27 10)
    db 5, "MV0,8  " ; 11: MOVE R0,R8 (28 10)
    db 6, "ADD R1 " ; 12: 51
    db 6, "ADD R2 " ; 13: 52
    db 6, "ADD R3 " ; 14: 53
    db 6, "ADD R4 " ; 15: 54
    db 6, "ADD R5 " ; 16: 55
    db 6, "ADD R7 " ; 17: 57
    db 6, "ADD R8 " ; 18: 58
    db 6, "SUB R1 " ; 19: 61
    db 6, "SUB R2 " ; 20: 62
    db 6, "SUB R3 " ; 21: 63
    db 6, "SUB R7 " ; 22: 67
    db 6, "SUB R8 " ; 23: 68
    db 6, "XOR R7 " ; 24: 3D C7
    db 6, "XOR R8 " ; 25: 3D C8
    db 6, "XOR R1 " ; 26: 3D C1
    db 6, "XOR R2 " ; 27: 3D C2
    db 6, "AND R7 " ; 28: 77
    db 6, "ADD R0 " ; 29: 50
    db 3, "ASR    " ; 30: 96
    db 3, "HIB    " ; 31: C0
    db 6, "MUL #3 " ; 32: 3E 83
    db 6, "MUL R7 " ; 33: 87
    db 6, "MUL R8 " ; 34: 88
    db 7, "GETBS S" ; 35: 9E 1E 59 3F EF (SIN)
    db 7, "GETBS C" ; 36: 9E 1E 5A 3F EF (COS)
    db 6, "MIX R7 " ; 37: 57 96 (ADD R7; ASR)
    db 6, "MIX R8 " ; 38: 58 96 (ADD R8; ASR)
    db 4, "STOP   " ; 39: HALT -> Epilogue + STOP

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
    lda $4210                ; Acknowledge NMI
    rep #$20
    inc !TEL_VBLANKS
    lda #$0001
    sta !NMI_FLAG

    ; 60Hz Auto-Joypad Read (runs even while GSU-2 is busy -> ZERO dropped taps!)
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
    ; A ($0080): seed += 257 ($0101) & compile brand-new raw GSU-2 machine code!
    and #$0080
    beq .nj_right
    lda !PEND_SEED : clc : adc #$0101 : sta !PEND_SEED
    lda #$0001 : sta !REGEN_REQ
.nj_right:
    ; Right ($0100): seed += 1 & regenerate!
    lda !JOY_NEW : and #$0100
    beq .nj_left
    inc !PEND_SEED
    lda #$0001 : sta !REGEN_REQ
.nj_left:
    ; Left ($0200): seed -= 1 & regenerate!
    lda !JOY_NEW : and #$0200
    beq .nj_up
    dec !PEND_SEED
    lda #$0001 : sta !REGEN_REQ
.nj_up:
    ; Up ($0800): seed += 16 & regenerate!
    lda !JOY_NEW : and #$0800
    beq .nj_down
    lda !PEND_SEED : clc : adc #$0010 : sta !PEND_SEED
    lda #$0001 : sta !REGEN_REQ
.nj_down:
    ; Down ($0400): seed -= 16 & regenerate!
    lda !JOY_NEW : and #$0400
    beq .nj_r
    lda !PEND_SEED : sec : sbc #$0010 : sta !PEND_SEED
    lda #$0001 : sta !REGEN_REQ
.nj_r:
    ; R ($0010) or SELECT ($2000): next prompt (0..5) & regenerate!
    lda !JOY_NEW : and #$2010
    beq .nj_l
    lda !PEND_VIBE : inc a
    cmp #$0006 : bcc .nj_sv
    lda #$0000
.nj_sv:
    sta !PEND_VIBE
    lda #$0001 : sta !REGEN_REQ
.nj_l:
    ; L ($0020): prev prompt (0..5) & regenerate!
    lda !JOY_NEW : and #$0020
    beq .nj_x
    lda !PEND_VIBE
    bne .nj_dv
    lda #$0006
.nj_dv:
    dec a
    sta !PEND_VIBE
    lda #$0001 : sta !REGEN_REQ
.nj_x:
    ; X ($0040): toggle live raw hex + GSU-2 disassembly HUD!
    lda !JOY_NEW : and #$0040
    beq .nj_st
    lda !ASM_SHOW : eor #$0001 : sta !ASM_SHOW
    lda #$0001 : sta !HUD_DIRTY
.nj_st:
    ; START ($1000): pause / resume animation time T!
    lda !JOY_NEW : and #$1000
    beq .nmi_done
    lda !PAUSED : eor #$0001 : sta !PAUSED
    lda #$0001 : sta !HUD_DIRTY
.nmi_done:
    pla
    plp
    rti

; Launch ROM Engine A / Emitter (PBR=$01, R15=$8000)
WramRunGsuDest:
    rep #$20
    lda #$8000
    sta $301E                ; R15 = $8000 -> GO!
    sep #$20
.wait_gsu:
    lda $3030
    and #$20
    bne .wait_gsu
    lda #$03                 ; RON=0, RAN=0, HT=00, MD=11
    sta $303A
    rts

; Launch AI-WRITTEN RAW GSU-2 MACHINE CODE IN CART SRAM (PBR=$70, R15=$0100!)
WramRunJitDest:
    rep #$20
    lda #$0100
    sta $301E                ; R15 = $0100 (in PBR=$70 Cart SRAM!) -> GO!
    sep #$20
.wait_jit:
    lda $3030
    and #$20
    bne .wait_jit
    lda #$03                 ; RON=0, RAN=0, HT=00, MD=11
    sta $303A
    rts
base off
WramCodeEnd:

; Include 4bpp HUD font + chrome tiles (6656 B = 208 tiles) in Bank $00
HudFontData:
    incbin "../out/hud_font.bin"

; ============================================================================
; Bank $01: SuperFX GSU-2 Engine A (1.58-Bit MinGRU + Raw Machine-Code Emitter)
; ============================================================================
incsrc "gsu_jit.asm"

; Pad code base to exact 64 KB ($01:FFFF); Bank $41 (SJIT v1) patched by build.py!
org $01FFFF
    db $00
