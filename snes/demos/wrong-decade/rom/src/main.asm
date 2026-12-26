; ============================================================================
; WRONG DECADE — 60-Second SNES SuperFX GSU-2 + SPC700 Demoscene Trackmo
; ============================================================================
; 512 KB LoROM ($00..$0F, GSU linear $40..$47), SuperFX GSU-2 @ 21.47 MHz,
; 64 KB Cart SRAM ($70:0000..$70:FFFF), Sony SPC700 + S-DSP @ 150 BPM.
; ============================================================================

asar 1.90
lorom

incsrc "gsu_defs.inc"
incsrc "cpu_defs.inc"
incsrc "../out/asset_addrs.inc"

; ---- SNES 512 KB SuperFX LoROM Header ($00:FFB0..$00:FFFF) ----
org $00FFB0
    db "01"                  ; Maker code
    db "WD93"                ; Game code
    db 0,0,0,0,0,0
    db $00                   ; Expansion Flash (none)
    db $06                   ; Expansion SRAM: 64 KB ($70:0000-$70:FFFF)
    db $00, $00

org $00FFC0
    db "WRONG DECADE         " ; 21-byte title
    db $20                   ; Slow LoROM
    db $15                   ; SuperFX + RAM + Battery
    db $09                   ; 512 KB ROM!
    db $00                   ; Standard RAM (0; SuperFX uses $FFBD)
    db $01                   ; USA / NTSC 60 Hz
    db $33                   ; Extended header valid
    db $01                   ; Version 1.0
    dw $0000, $FFFF          ; Patched by build.py

org $00FFE4
    dw EmptyHandler, EmptyHandler, EmptyHandler, NmiVector, EmptyHandler, IrqVector
org $00FFF4
    dw EmptyHandler, EmptyHandler, EmptyHandler, EmptyHandler, Reset, EmptyHandler

; ============================================================================
; Bank $00: 65C816 Boot, IPL Upload, Scene Loaders, Composer, Timeline & WRAM Engine
; ============================================================================
org $008000
arch 65816

EmptyHandler:
    rti

NmiVector:
    jml $7E0200

IrqVector:
    jml $7E0204

; ---- Patchable Boot Config ($00:8010 — for automated bsnes verification!) ----
org $008010
BootConfig:
    dw 0                     ; +0: DEFAULT_SEED_IDX (0..15)
    db 0                     ; +2: BENCH_MODE (0=full 60s demo, 1=MinGRU golden/speed benchmark)
    db 1                     ; +3: START_BAR (1..37, default 1)
    dw 0, 0

Reset:
    sei
    clc
    xce                      ; Native 65C816 mode
    rep #$38
    ldx #$1EFF : txs         ; Stack at $1EFF ($1F00..$1FFF = Composer low-WRAM state!)
    lda #$0000 : tcd
    sep #$20
    lda #$00 : pha : plb

    ; Forced blank & disable interrupts/DMA/HDMA
    lda #$80 : sta $2100
    stz $4200 : stz $420B : stz $420C
    stz $2105 : stz $2106 : stz $2107 : stz $2108 : stz $2109
    stz $210B : stz $210C
    stz $2123 : stz $2125 : stz $212C : stz $212D : stz $212E : stz $212F
    stz $2130 : stz $2131

    ; Zero Direct Page ($0000..$00FF)
    rep #$30
    ldx #$0000
.clr_dp:
    stz $0000,x : inx : inx : cpx #$0100 : bne .clr_dp

    ; Zero Low-WRAM state ($1F00..$27FF), v5 Visualizer RAM ($C000..$C5FF), & both HDMA banks ($7E/$7F:$8000..$91FF)!
    ldx #$1F00
    lda #$0000
.clr_w2:
    sta.l $7E0000,x : inx : inx : cpx #$2800 : bne .clr_w2
    ldx #$C000
.clr_v5:
    sta.l $7E0000,x : inx : inx : cpx #$C800 : bne .clr_v5
    ldx #$8000
.clr_hb:
    sta.l $7E0000,x : sta.l $7F0000,x : inx : inx : cpx #$9200 : bne .clr_hb
    sep #$20 : lda #$7E : sta.l $7E0000+!HDMA_BACK_BANK : rep #$20

    ; Ensure GSU-2 stopped & SNES owns ROM+SRAM
    sep #$20
    lda #$03 : sta $303A     ; SCMR: RON=0, RAN=0, HT=00, MD=11
    lda #$A0 : sta $3037     ; CFGR: IRQ masked, fast multiplier
    lda #$01 : sta $3038     ; SCBR: $01 -> FB @ $70:0400
    lda #$01 : sta $3039     ; CLSR: 21.47 MHz high-speed mode!

    ; Zero Cart SRAM header ($70:0000..$70:01FF)
    rep #$30
    ldx #$0000 : lda #$0000
.clr_sr:
    sta.l $700000,x : inx : inx : cpx #$0200 : bne .clr_sr

    ; Write 8-byte signatures for cycle-accurate bsnes retro_serialize() telemetry!
    ;   WRAM $7E:01F8 = "WDWRAM93" | Cart SRAM $70:01F8 = "WDSRAM93"
    lda #$4457 : sta.l $7E01F8 : sta.l $7001F8 ; "WD"
    lda #$5257 : sta.l $7E01FA                 ; "WR"
    lda #$4D41 : sta.l $7E01FC                 ; "AM"
    lda #$3339 : sta.l $7E01FE : sta.l $7001FE ; "93"
    lda #$5253 : sta.l $7001FA                 ; "SR"
    lda #$4D41 : sta.l $7001FC                 ; "AM"

    ; Copy WRAM-resident 60 Hz Engine -> $7E:0200 & v5 Winamp/Scope/Tracker Engine -> $7E:A000!
    ldx #$0000
.cp_wram:
    lda.l WramCodeSrc,x : sta.l $7E0200,x
    inx : inx : cpx.w #(WramCodeEnd-WramCodeSrc+1) : bcc .cp_wram
    ldx #$0000
.cp_v5w:
    lda.l V5CodeSrc,x : sta.l $7EA000,x
    inx : inx : cpx.w #(V5CodeEnd-V5CodeSrc+1) : bcc .cp_v5w

    ; Install SuperFX RON=1 WRAM NMI ($0108) and IRQ ($010C) trampolines!
    sep #$20
    lda #$4C : sta $0108 : sta $010C
    rep #$20
    lda.w #$0200 : sta $0109
    lda.w #$0204 : sta $010D

    ; Clear all 64 KB VRAM to 0
    sep #$20 : lda #$80 : sta $2115
    rep #$20
    stz $2116
    lda #$1809 : sta $4300
    lda.w #ZeroWord : sta $4302
    stz $4305
    sep #$20 : stz $4304 : lda #$01 : sta $420B

    ; Configure PPU Mode 3 per storyboard §9.3 & ASSET_ABI §0:
    ;   BG1 = 8bpp 3DGS (FB A @ $0000, FB B @ $3000; Window map @ $2800, Kaleido @ $2C00)
    ;   BG2 = 4bpp Art  (chars @ $7000; 64x32 map @ $5800)
    ;   OBJ = 4bpp      (chars @ $6000; 8x8 / 16x16)
    lda #$03 : sta $2105     ; Mode 3
    lda #$28 : sta $2107     ; BG1SC = $28 (word $2800 window map)
    lda #$59 : sta $2108     ; BG2SC = $59 (word $5800, 64x32 horizontal wrap!)
    lda #$70 : sta $210B     ; BG1=$0000 (Buf A), BG2=$7000
    lda #$03 : sta $2101     ; OBSEL: 8x8/16x16 @ word $6000
    lda #$11 : sta $212C     ; Start with BG1 + OBJ only (BG2 enabled at Bar 3!)
    stz $212D

    ; Upload static BG1 tilemaps: Window ($2800, 2KB) & Kaleidoscope ($2C00, 2KB)!
    jsr UploadStaticVramAssets

    ; Copy static WRAM LUT mirrors (SIN256, MINT_RAMP, SKY, LOGO_COP, SHADE, ENV, TRENCH, SCROLLER!)
    jsr InitWramTables

    ; Initialize double-buffer dirty rect bounds
    rep #$20
    lda.w #0  : sta.l $700000+!V_MIN_TX : sta.l $700000+!V_MIN_TY
    lda.w #19 : sta.l $700000+!V_MAX_TX
    lda.w #15 : sta.l $700000+!V_MAX_TY
    lda.w #20 : sta !BUF_A_MINTX : sta !BUF_B_MINTX
    lda.w #$FFFF : sta !BUF_A_MAXTX : sta !BUF_B_MAXTX
    lda.w #16 : sta !BUF_A_MINTY : sta !BUF_B_MINTY
    lda.w #$FFFF : sta !BUF_A_MAXTY : sta !BUF_B_MAXTY
    lda.w #1024 : sta.l $700000+!V_CULL_T ; ASSET_ABI §1.2 back-face cull threshold!
    lda.w #1 : sta.l $700000+!V_MORPH_PRE ; pre-partitioned bunny(32..111)+dragon(112..191)!
    lda.w #190 : sta.l $700000+!V_SINGLE_COL ; pure white single splat!
    lda.w #5   : sta !ACT_SINGLE_R
    lda.w #15  : sta !MASTER_BRIGHT
    lda.w #1   : sta !TEL_GRID_VBL

    ; ---- Boot Seed Selector (default Seed 0; hold SELECT -> step 0..15; hold X -> random!) ----
    ; Poll joypad once via Auto-Joypad after 1 VBlank? Read directly after enabling $4200=$01!
    sep #$20 : lda #$01 : sta $4200
    ; Wait a short loop for initial joypad latch if held at power-on
    rep #$20
    lda BootConfig+0 : and #$000F : asl a : tax
    lda.l $420000+!ML_SEEDS_OFF,x : sta !TEL_SEED
    ; Also read $4218 after IPL upload to honor SELECT/X held at boot!

    ; ---- Check BENCH_MODE (1 = standalone MinGRU speed + golden-vector test!) ----
    sep #$20
    lda BootConfig+2
    beq .boot_normal
    jmp RunMinGruBenchmark

.boot_normal:
    ; ---- Upload SPC700 Chiptracker Driver + Chip Soundfont + Order Table (~0.25 s) ----
    jsr BootUploadSpc700

    ; Check boot-held SELECT ($2000) or X ($0040) after IPL (~15 frames elapsed)
    rep #$20
    lda $4218
    bit #$2000 : beq .no_sel_boot
    lda BootConfig+0 : inc a : and #$000F : asl a : tax
    lda.l $420000+!ML_SEEDS_OFF,x : sta !TEL_SEED
.no_sel_boot:
    lda $4218
    bit #$0040 : beq .no_x_boot
    lda $2137 : lda $213C : xba : eor #$5A93 : sta !TEL_SEED
.no_x_boot:

    ; Initialize MinGRU session (M_CMD=0) + prime <BOS> (109)
    jsr ComposerInit

    ; Initialize default HDMA (pure #FFFFFF 2x2 CRT Power-On pinpoint on #000000 — NO grey diamond!) & OAM
    rep #$20
    lda.w #5 : sta !BG0_MODE
    lda.w #161 : sta !CRT_PHASE
    lda.w #1 : sta !FROZEN_BG1
    stz !BOOKEND_SPARK
    jsl $7E0214              ; WramBuildHdmaTables
    jsl $7E0208              ; WramBuildOam

    ; Configure V-IRQ @ Scanline 208 + NMI @ 225 + Auto-Joypad ($4200 = $A1)!
    rep #$20
    lda.w #208 : sta $4209   ; VTIME = 208
    sep #$20
    lda $4210 : lda $4211
    lda #$A1 : sta $4200     ; NMI + V-IRQ + Auto-Joypad!
    cli

    ; Start SPC700 Chiptracker at START_BAR (default 1) with PWM enabled (cfg=$01)!
    sep #$20
    lda BootConfig+3 : sta $2141 ; start_bar = 1
    lda #$01         : sta $2142 ; cfg_flags: bit0 = PWM enable!
    stz $2143
    lda #$01                     ; CMD_START
    jsl $7E0210
    rep #$20
    lda BootConfig+3 : and #$00FF : sta !SPC_BAR : sta !TEL_BAR
    lda #$FFFF : sta !SPC_PREV_ROW
    lda #$4000 : sta !PERSP_K

; ============================================================================
; MAIN LOOP: (bar, row) Timeline -> MinGRU Composer (W1..W4) + 3DGS Render!
; ============================================================================
MainLoop:
    rep #$30
    ; 1. Update Timeline Sequencer strictly from SPC700 (bar, row)!
    jsr UpdateTimeline

    ; 2. Handle v9 Zero-Spoiler 5-Window MinGRU Schedule (44.5 bars = 71.2s):
    ;    W1=b1, W2=b2 slack, W3=b3..4+b7..14 silent slack (paused during b5..6 Vertigo Dolly Zoom!),
    ;    W3B=b10..18 silent slack, W4=b27 r8..b29 r7 On-Stage Live Proof (paced 1 step / 2 VBl)!
    lda !COMP_WIN : beq + : jmp .has_cwin : +
    lda !SPC_BAR : cmp.w #3 : bcs + : jmp .do_3dgs : +
    ; Safety net: finish any W2 tail immediately
    lda !COMP_DONE_MASK : bit #$0002 : bne .chk_w3_slack
    lda.w #2 : sta !COMP_WIN : jsr ComposerStepWindow : stz !COMP_WIN : jmp .do_3dgs
.chk_w3_slack:
    ; v9 W3 (1994 Seed B): silent slack on b3..4 + b7..13 (skip b5..6 Vertigo Dolly Zoom!), urgent b14!
    bit #$0004 : bne .chk_w3b_slack
    lda !SPC_BAR : cmp.w #5 : beq .skip_w3_dz : cmp.w #6 : beq .skip_w3_dz
    cmp.w #14 : bcs .w3_go
    lda !TEL_VBLANKS : sec : sbc !CS_W3_VBL : cmp.w #8 : bcs + : jmp .do_3dgs : +
.w3_go:
    lda !TEL_VBLANKS : sta !CS_W3_VBL
    lda.w #3 : sta !COMP_WIN : jsr ComposerStepWindow : stz !COMP_WIN : jmp .do_3dgs
.skip_w3_dz:
    jmp .do_3dgs
.chk_w3b_slack:
    ; v9 W3B (2029 Seed C): silent slack right after W3 (1 step / >=8 VBl across b10..17, urgent b18!)
    bit #$0010 : bne .chk_w4_tail
    lda !SPC_BAR : cmp.w #18 : bcs .w3b_go
    lda !TEL_VBLANKS : sec : sbc !CS_W3B_VBL : cmp.w #8 : bcs + : jmp .do_3dgs : +
.w3b_go:
    lda !TEL_VBLANKS : sta !CS_W3B_VBL
    lda.w #!WIN_W3B : sta !COMP_WIN : jsr ComposerStepWindow : stz !COMP_WIN : jmp .do_3dgs
.chk_w4_tail:
    ; Safety net for W4 ONLY once b30+ starts (never fires since W4 finishes by b28 r14 during Live Proof!)
    lda !SPC_BAR : cmp.w #30 : bcc .go_3d_chk
    lda !COMP_DONE_MASK : bit #$0008 : bne .go_3d_chk
    lda.w #4 : sta !COMP_WIN : jsr ComposerStepWindow : stz !COMP_WIN
.go_3d_chk:
    jmp .do_3dgs

.has_cwin:
    cmp.w #2 : beq .chk_w2_slack
    cmp.w #4 : beq .chk_w4_proof

    ; W1 (Bar 1 DECRUNCH): Run 1 MinGRU token step (v11: BG1 frozen -> CRT Power-On runs at 60 FPS in NMI!)
    dec a : asl a : tax : lda.l WinBitLut,x : and !COMP_DONE_MASK : bne .fz_wait
    jsr ComposerStepWindow
    lda !FROZEN_BG1 : bne .w1_skip_gsu
    lda !COMP_WIN : cmp.w #1 : beq .do_3dgs
.w1_skip_gsu:
    jmp MainLoop

.chk_w4_proof:
    ; v12.1 W4 On-Stage Live Proof (b27 r10..b29 r7 = 168 VBl): paced 2.5 VBl/step (2/3 alternating)
    ; so white write-head glides smoothly to right edge RIGHT at b29 r6 (ZERO stall at right edge!)
    lda !COMP_DONE_MASK : bit #$0008 : bne .fz_wait
    lda !SPC_BAR : cmp.w #29 : bcc .w4_pace
    lda !SPC_ROW : cmp.w #6 : bcs .w4_go
.w4_pace:
    lda !TEL_ML_STEPS : and #$0001 : clc : adc.w #2 : sta !TMP0 ; 2 or 3 VBl alternating = 2.50 VBl/step!
    lda !TEL_VBLANKS : sec : sbc !CS_W4_VBL : cmp !TMP0 : bcc .fz_wait
.w4_go:
    lda !TEL_VBLANKS : sta !CS_W4_VBL
    jsr ComposerStepWindow
    jmp MainLoop

.chk_w2_slack:
    ; W2 (Bar 2 FISSION): Finish LEAD_A cleanly inside Bar 2!
    lda !COMP_DONE_MASK : bit #$0002 : bne .do_3dgs
    lda !SPC_ROW : cmp.w #12 : bcs .w2_finish ; rows 12..15: prioritize finishing remaining steps!
    cmp !TMP5 : bne .do_3dgs                  ; rows 0..11: render new row's fission frame FIRST!
    lda !VBL_SUB : cmp.w #5 : bcs .w2_wait
.w2_finish:
    jsr ComposerStepWindow
.w2_wait:
    jmp MainLoop

.fz_wait:
    lda !FROZEN_BG1 : beq .do_3dgs
    wai
    jmp MainLoop

.do_3dgs:
    lda !FROZEN_BG1 : beq .go_3dgs
    wai
    jmp MainLoop

.go_3dgs:
    ; Remember row rendered (for Bar 2 Fission slack detection)
    lda !SPC_ROW : sta !TMP5
    lda !TEL_VBLANKS : sta !PREV_VBL

    ; Write 3DGS frame parameters into Cart SRAM $70:0000..
    jsr WriteGsuFrameParams

    ; Launch GSU-2 for 3DGS frame (NMI & V-IRQ run 60 Hz PPU/HDMA/OAM/DMA in parallel!)
    lda #$0000 : sta.l $700000+!V_GSU_CMD
    jsl $7E020C

    ; Read back GSU outputs: visible count, spout/ear anchors (+48 screen offset), MRI cut_y (+48)!
    rep #$20
    lda.l $700000+!V_VISCNT : sta !TEL_VISIBLE
    lda.l $700000+!V_ANC0_SX : clc : adc.w #48 : sta !ANCHOR0_SX
    lda.l $700000+!V_ANC0_SY : clc : adc.w #48 : sta !ANCHOR0_SY
    lda.l $700000+!V_ANC1_SX : clc : adc.w #48 : sta !ANCHOR1_SX
    lda.l $700000+!V_ANC1_SY : clc : adc.w #48 : sta !ANCHOR1_SY
    lda !ACT_ANC_EN : bit #$0004 : beq .no_cut_y
    lda.l $700000+!V_CUT_SY  : clc : adc.w #48 : clc : adc !BG1_SCR_Y : sta !PEND_LASER_Y
.no_cut_y:

    ; Wait until BOTH previous DMA AND pending grid flip complete before staging new back buffer (zero VRAM tear!)
.wt_dma:
    lda !DMA_ACTIVE : ora !FLIP_READY : ora !DMA_PENDING : bne .wt_dma
    jsr StageDirtyRectToWram

    ; Compute instantaneous FPS telemetry
    rep #$20
    lda !TEL_VBLANKS : sec : sbc !PREV_VBL
    bne .nz_dt : lda #$0001
.nz_dt:
    sta !TEL_LASTVBL
    sep #$20 : lda #60 : sta $4204 : stz $4205
    lda !TEL_LASTVBL : sta $4206
    nop : nop : nop : nop : nop : nop : nop : nop
    rep #$20 : lda $4214 : sta !TEL_FPS

    jmp MainLoop

; ============================================================================
; RunMinGruBenchmark: Standalone MinGRU Speed & Golden-Vector Verification Mode
; Runs ALL 4 windows (all 13 units) back-to-back with NMI counting VBlanks,
; recording per-step (in_tok, out_tok, rng, h1[0..3]) in SRAM $70:C400!
; ============================================================================
RunMinGruBenchmark:
    sep #$20 : lda $4210 : lda #$81 : sta $4200 ; NMI only (counts 60 Hz VBlanks!)
    cli
    ; Disable SPC uploads during standalone ML benchmark by patching? No — stub SPC handles or we check!
    ; Actually upload stub SPC first so CMD_UPLOAD_UNIT/CMD_BLIP handshakes succeed cleanly!
    sei : stz $4200
    jsr BootUploadSpc700
    sep #$20 : lda $4210 : lda #$81 : sta $4200
    cli

    jsr ComposerInit
    rep #$20
    lda !TEL_VBLANKS : sta !PREV_VBL
    ; v7: Run ALL 5 windows back-to-back (W1, W2, W3, W3B, W4 -> linear stage machine) under COMP_WIN=4!
    lda.w #4 : sta !COMP_WIN
.bm_lp:
    lda !COMP_DONE_MASK : bit #$0008 : bne .bm_done
    jsr ComposerStepWindow
    bra .bm_lp
.bm_done:
    rep #$20
    lda !TEL_VBLANKS : sec : sbc !PREV_VBL : sta !TEL_ML_VBL
    lda #$BEEF : sta.l $700000+!M_DONE ; signal benchmark complete!
.bm_halt:
    wai : bra .bm_halt

; ============================================================================
; WriteGsuFrameParams: Copy scene/camera/VFX state -> Cart SRAM $70:0000..
; ============================================================================
WriteGsuFrameParams:
    rep #$30
    lda !CAM_YAW       : sta.l $700000+!V_YAW
    lda !CAM_PITCH     : sta.l $700000+!V_PITCH
    lda !CAM_DIST      : sta.l $700000+!V_CAMDIST
    lda !ACT_NSPLATS   : sta.l $700000+!V_NSPLATS
    lda !ACT_RMODE     : sta.l $700000+!V_RMODE
    lda !ACT_FLAGS     : sta.l $700000+!V_FLAGS
    lda !ACT_RAD_SCALE : sta.l $700000+!V_RAD_SCALE
    lda !ACT_POS_SCALE : sta.l $700000+!V_POS_SCALE
    lda !ACT_CUT_Y     : sta.l $700000+!V_CUT_Y
    lda !ACT_SINGLE_R  : sta.l $700000+!V_SINGLE_R
    lda !ACT_ANC_EN    : sta.l $700000+!V_ANCHOR_EN
    lda !TEL_VFX_MODE            : sta.l $700000+!V_VFX_MODE
    lda !ACT_VFX_PH    : sta.l $700000+!V_VFX_PHASE
    lda !ACT_VFX_AMP   : sta.l $700000+!V_VFX_AMP
    lda !PERSP_K       : sta.l $700000+!V_PERSP_K
    lda !TEL_SCENE_ID            : sta.l $700000+!V_SCENE_IDX
    ; v12.1: With Col B Solid-Core stamps, $0800 back-face cull on BOTH Teapot & T-800 is 100% solid & 12+ FPS!
    cmp.w #!SC_DIGITS : beq .cull_dig
    lda.w #$0800 : bra .cull_st
.cull_dig:
    lda.w #$0400
.cull_st:
    sta.l $700000+!V_CULL_T
    lda !TEL_SCENE_ID

    ; Lookup Scene A (bank, off) from SceneBankOffTable[TEL_SCENE_ID]
    asl a : asl a : tax
    lda.l SceneBankOffTable+0,x : sta.l $700000+!V_SPLOFF
    lda.l SceneBankOffTable+2,x : sta.l $700000+!V_SPLBANK

    ; Lookup Scene B (bank, off) from SceneBankOffTable[ACT_SCENE_B] (Act III Morph + v6 Act IV LSD Warp-Morph!)
    lda !ACT_SCENE_B : asl a : asl a : tax
    lda.l SceneBankOffTable+0,x : sta.l $700000+!V_SPLOFF_B
    lda.l SceneBankOffTable+2,x : sta.l $700000+!V_SPLBANK_B
    lda !ACT_NSPLATS            : sta.l $700000+!V_NSPLATS_B
    ; v10/v12.7 Switchable Anisotropic sidecar (offset, bank) for Scene A!
    ;   Disable aniso during GsuVfxMorph (VFX_MODE==6) since Morph stores idx&15 -> clean fast iso stamps!
    lda !TEL_VFX_MODE : cmp.w #6 : beq .sa_no_an
    lda !TEL_SCENE_ID : asl a : asl a : tax
    lda.l SceneAnisoTable+0,x : sta.l $700000+!V_ANISO_OFF
    lda.l SceneAnisoTable+2,x : sta.l $700000+!V_ANISO_BANK
    rts
.sa_no_an:
    lda #$0000 : sta.l $700000+!V_ANISO_OFF : sta.l $700000+!V_ANISO_BANK
    rts

SceneAnisoTable:
    dw !AN_TEAPOT_OFF,   !AN_TEAPOT_BANK   ; 0: SC_TEAPOT
    dw !AN_BUNNY_OFF,    !AN_BUNNY_BANK    ; 1: SC_BUNNY
    dw $0000,            $0000             ; 2: SC_DRAGON1024
    dw $0000,            $0000             ; 3: SC_DRAGON768
    dw !AN_DIGITS_OFF,   !AN_DIGITS_BANK   ; 4: SC_DIGITS
    dw $0000,            $0000             ; 5: SC_FAMILY
    dw !AN_ENDO1024_OFF, !AN_ENDO1024_BANK ; 6: SC_ENDO1024
    dw $0000,            $0000             ; 7: SC_ENDO768
    dw !AN_OHSHIT_OFF,   !AN_OHSHIT_BANK   ; 8: SC_OHSHIT
    dw $0000,            $0000             ; 9: SC_DIGITS_1993 (512-splat morph pair -> fast iso stamps!)
    dw $0000,            $0000             ; 10: SC_DIGITS_2026

SceneBankOffTable:
    dw !SC_TEAPOT_OFF,      !SC_TEAPOT_BANK
    dw !SC_BUNNY_OFF,       !SC_BUNNY_BANK
    dw !SC_DRAGON1024_OFF,  !SC_DRAGON1024_BANK
    dw !SC_DRAGON768_OFF,   !SC_DRAGON768_BANK
    dw !SC_DIGITS_OFF,      !SC_DIGITS_BANK
    dw !SC_FAMILY_OFF,      !SC_FAMILY_BANK
    dw !SC_ENDO1024_OFF,    !SC_ENDO1024_BANK
    dw !SC_ENDO768_OFF,     !SC_ENDO768_BANK
    dw !SC_OHSHIT_OFF,      !SC_OHSHIT_BANK
    dw !SC_DIGITS_1993_OFF, !SC_DIGITS_1993_BANK
    dw !SC_DIGITS_2026_OFF, !SC_DIGITS_2026_BANK

; ============================================================================
; StageDirtyRectToWram: Union 2D dirty rect & DMA Cart SRAM -> WRAM $7F:0000!
; ============================================================================
StageDirtyRectToWram:
    rep #$30
    lda.l $700000+!V_MIN_TX : sta !TMP0
    lda.l $700000+!V_MAX_TX : sta !TMP1
    lda.l $700000+!V_MIN_TY : sta !TMP2
    lda.l $700000+!V_MAX_TY : sta !TMP3

    lda !VR_BUF_IDX : bne .st_b
    lda !BUF_A_MINTX : cmp !TMP0 : bcs .a_x0 : sta !DMA_MINTX : bra .a_x1
.a_x0: lda !TMP0 : sta !DMA_MINTX
.a_x1:
    lda !BUF_A_MAXTX : cmp !TMP1 : bpl .a_x2 : lda !TMP1
.a_x2:
    sec : sbc !DMA_MINTX : bpl .a_xok : jmp .st_empty
.a_xok:
    inc a : sta !DMA_NCOLS
    lda !BUF_A_MINTY : cmp !TMP2 : bcs .a_y0 : sta !DMA_MINTY : bra .a_y1
.a_y0: lda !TMP2 : sta !DMA_MINTY
.a_y1:
    lda !BUF_A_MAXTY : cmp !TMP3 : bpl .a_y2 : lda !TMP3
.a_y2:
    sec : sbc !DMA_MINTY : bpl .a_yok : jmp .st_empty
.a_yok:
    inc a : sta !DMA_NROWS
    lda !TMP0 : sta !BUF_A_MINTX : lda !TMP1 : sta !BUF_A_MAXTX
    lda !TMP2 : sta !BUF_A_MINTY : lda !TMP3 : sta !BUF_A_MAXTY
    lda #$0000 : sta !DMA_VRAM_ROW : bra .st_copy

.st_b:
    lda !BUF_B_MINTX : cmp !TMP0 : bcs .b_x0 : sta !DMA_MINTX : bra .b_x1
.b_x0: lda !TMP0 : sta !DMA_MINTX
.b_x1:
    lda !BUF_B_MAXTX : cmp !TMP1 : bpl .b_x2 : lda !TMP1
.b_x2:
    sec : sbc !DMA_MINTX : bpl .b_xok : jmp .st_empty
.b_xok:
    inc a : sta !DMA_NCOLS
    lda !BUF_B_MINTY : cmp !TMP2 : bcs .b_y0 : sta !DMA_MINTY : bra .b_y1
.b_y0: lda !TMP2 : sta !DMA_MINTY
.b_y1:
    lda !BUF_B_MAXTY : cmp !TMP3 : bpl .b_y2 : lda !TMP3
.b_y2:
    sec : sbc !DMA_MINTY : bpl .b_yok : jmp .st_empty
.b_yok:
    inc a : sta !DMA_NROWS
    lda !TMP0 : sta !BUF_B_MINTX : lda !TMP1 : sta !BUF_B_MAXTX
    lda !TMP2 : sta !BUF_B_MINTY : lda !TMP3 : sta !BUF_B_MAXTY
    lda #$3000 : sta !DMA_VRAM_ROW : bra .st_copy

.st_empty:
    stz !DMA_TILES : jmp .st_arm

.st_copy:
    lda !DMA_MINTY : asl a : asl a : asl a : asl a : asl a
    clc : adc !DMA_VRAM_ROW : sta !DMA_VRAM_ROW
    lda !DMA_NROWS : asl a : asl a : asl a : asl a : asl a : asl a : sta !DMA_COL_B
    sep #$20 : lda !DMA_NCOLS : sta $4202 : lda !DMA_NROWS : sta $4203
    nop : nop : nop : nop
    rep #$20 : lda $4216 : sta !DMA_TILES

    lda !DMA_MINTY : asl a : asl a : asl a : asl a : asl a : asl a : sta !TMP0
    lda !DMA_MINTX : xba : asl a : asl a : clc : adc #$0400 : adc !TMP0 : sta !TMP2

    sep #$20 : stz $2181 : stz $2182 : lda #$01 : sta $2183 ; WRAM $7F:0000
    rep #$20 : lda !DMA_NCOLS : sta !TMP1
.cp_lp:
    ; Stream each column in <=512 B atomic bursts (<=3.1 scanline IRQ latency!) so V-IRQ NEVER slips!
    lda !DMA_COL_B : cmp.w #513 : bcc .cp_1chk
    ; Split column into two halves: 512 B + (DMA_COL_B - 512) B!
    php : sei
    lda #$8000 : sta $4300
    lda !TMP2  : sta $4302
    lda.w #512 : sta $4305
    sep #$20 : lda #$70 : sta $4304 : lda #$01 : sta $420B
    plp
    rep #$20
    php : sei
    lda #$8000 : sta $4300
    lda !TMP2  : clc : adc.w #512 : sta $4302
    lda !DMA_COL_B : sec : sbc.w #512 : sta $4305
    sep #$20 : lda #$70 : sta $4304 : lda #$01 : sta $420B
    plp
    bra .cp_nxt
.cp_1chk:
    php : sei
    lda #$8000 : sta $4300
    lda !TMP2  : sta $4302
    lda !DMA_COL_B : sta $4305
    sep #$20 : lda #$70 : sta $4304 : lda #$01 : sta $420B
    plp
.cp_nxt:
    rep #$20 : lda !TMP2 : clc : adc #$0400 : sta !TMP2
    dec !TMP1 : bne .cp_lp

.st_arm:
    rep #$20
    ; v12.7 Fix #5: Race-free GSU-flip palette tag — arm !DEFER_PAL_FLIP for THIS exact finished GSU frame!
    lda !DEFER_PAL_ARM : beq .st_ndp
    stz !DEFER_PAL_ARM
    lda #$0001 : sta !DEFER_PAL_FLIP
.st_ndp:
    lda !VR_BUF_IDX : sta !PEND_BUF_IDX
    eor #$0001 : sta !VR_BUF_IDX
    lda #$0001 : sta !DMA_PENDING
    rts

; ============================================================================
; BootUploadSpc700: Sony IPL Upload ($0200) + CMD_UPLOAD_BULK ($1800, $1400)!
; Matches spc/SPC_ABI.md v1.0 §2 & §3.2 bit-for-bit!
; ============================================================================
BootUploadSpc700:
    rep #$20
.wait_bbaa:
    lda $2140 : cmp #$BBAA : bne .wait_bbaa

    ; 1. Upload spc_driver.bin -> ARAM $0200 via Sony IPL ($CC kick)
    lda.w #!SPC_DRV_OFF  : sta !IPL_SRC_L
    sep #$20 : lda.b #!SPC_DRV_BANK : sta !IPL_SRC_B
    rep #$20 : lda.w #!SPC_DRV_LEN : sta !IPL_LEN
    ldx #$0200 : sep #$20 : lda #$CC
    jsr IplSendBlock

    ; 2. Execute SPC700 driver at ARAM $0200
    rep #$20 : lda #$0200 : sta $2142
    sep #$20 : stz $2141
    jsr IplNextKick : sta $2140
.wt_exec:
    cmp $2140 : bne .wt_exec

    ; Zero ports & wait for driver ready ($2140 == $00)
    stz $2140 : stz $2141 : stz $2142 : stz $2143
.wt_rdy:
    lda $2140 : bne .wt_rdy
    stz !IPC_SEQ

    ; 3. Bulk upload spc_soundfont_pack.bin -> ARAM $1800 (CMD $06)
    rep #$20
    lda.w #!SPC_PACK_OFF : sta !IPL_SRC_L
    sep #$20 : lda.b #!SPC_PACK_BANK : sta !IPL_SRC_B
    rep #$20
    lda.w #!SPC_PACK_TRIPS : sta !TMP0
    ldx #$1800
    jsr BootSendBulk3

    ; 4. Bulk upload spc_order_default.bin -> ARAM !SPC_ORD_ARAM ($1620 for 41-bar v8, $1400 for 38-bar!)
    rep #$20
    lda.w #!SPC_ORD_OFF : sta !IPL_SRC_L
    sep #$20 : lda.b #!SPC_ORD_BANK : sta !IPL_SRC_B
    rep #$20
    lda.w #!SPC_ORD_TRIPS : sta !TMP0
    ldx #!SPC_ORD_ARAM
    jsr BootSendBulk3
    rts

BootSendBulk3:
    ; X = ARAM dst, !TMP0 = triplet count, !IPL_SRC_L/B = 24-bit ROM src
    rep #$30
    stx !TMP1
    sep #$20
    lda !TMP1   : sta $2141
    lda !TMP1+1 : sta $2142
    stz $2143
    lda #$06                 ; CMD_UPLOAD_BULK
    jsl $7E0210

    lda !TMP0   : sta $2141  ; triplets_lo
    lda !TMP0+1 : sta $2142  ; triplets_hi
    stz $2143
    lda #$00
    jsl $7E0210

    rep #$30
    ldx !TMP0 : beq .bb_done
    ldy #$0000
.bb_lp:
    sep #$20
    lda [!IPL_SRC_L],y : sta $2141 : iny
    lda [!IPL_SRC_L],y : sta $2142 : iny
    lda [!IPL_SRC_L],y : sta $2143 : iny
    lda #$00
    jsl $7E0210
    dex : bne .bb_lp
.bb_done:
    rep #$30
    rts

IplNextKick:
    sep #$20 : lda !IPL_CNT : clc : adc #$02 : bne .nk_ok : inc a
.nk_ok: rts

IplSendBlock:
    sep #$20 : pha
    rep #$20 : txa : sta $2142
    sep #$20 : lda #$01 : sta $2141
    pla : sta $2140
.wt_k: cmp $2140 : bne .wt_k
    ldy #$0000
.tx:
    sep #$20
    lda [!IPL_SRC_L],y : sta $2141
    tya : sta $2140
.wt_b: cmp $2140 : bne .wt_b
    iny : cpy !IPL_LEN : bne .tx
    sep #$20 : tya : sta !IPL_CNT
    rts

; ============================================================================
; Static VRAM Init, WRAM Mirror Init & Act Loader Helpers
; ============================================================================
; Helper: DmaRomToVram(A=len, X=rom_off, Y=vram_word, !TMP0_lo=rom_bank)
DmaRomToVram:
    rep #$30
    sty $2116 : sta $4305 : stx $4302
    lda #$1801 : sta $4300
    sep #$20 : lda #$80 : sta $2115 : lda !TMP0 : sta $4304 : lda #$01 : sta $420B
    rep #$30 : rts

; Helper: CopyRomToWram(A=len, X=rom_off, Y=wram7E_off, !TMP0_lo=rom_bank)
; Interrupt-safe: streams in <=512 B atomic sei/cli bursts so NMI/V-IRQ Ch 0 NEVER collides!
CopyRomToWram:
    rep #$30
    sta !TMP1                ; remaining bytes
    stx !TMP2                ; src rom_off
    sty !TMP3                ; dst wram7E_off
.crw_lp:
    lda !TMP1 : beq .crw_done
    cmp.w #512 : bcc .crw_sz
    lda.w #512
.crw_sz:
    sta !TMP4                ; chunk len
    php : sei
    lda !TMP3 : sta $2181
    lda #$8000 : sta $4300
    lda !TMP2 : sta $4302
    lda !TMP4 : sta $4305
    sep #$20 : stz $2183 : lda !TMP0 : sta $4304 : lda #$01 : sta $420B
    plp
    rep #$30
    lda !TMP2 : clc : adc !TMP4 : sta !TMP2
    lda !TMP3 : clc : adc !TMP4 : sta !TMP3
    lda !TMP1 : sec : sbc !TMP4 : sta !TMP1
    bra .crw_lp
.crw_done:
    rts

UploadStaticVramAssets:
    ; 1. BG1 Window Tilemap ($2800, 2048 B) & Kaleidoscope Tilemap ($2C00, 2048 B)
    sep #$20 : lda #!A_BG1_WIN_MAP_BANK : sta !TMP0
    rep #$30 : lda.w #2048 : ldx.w #!A_BG1_WIN_MAP_OFF : ldy #$2800 : jsr DmaRomToVram
    sep #$20 : lda #!A_KALEIDO_MAP_BANK : sta !TMP0
    rep #$30 : lda.w #2048 : ldx.w #!A_KALEIDO_MAP_OFF : ldy #$2C00 : jsr DmaRomToVram

    ; 2. BG2 Logo Tiles ($7000, char 0..140) + Stars Tiles ($7A00, char 160+) + Permanent v5 Winamp EQ ($7D90, char 217..231)!
    sep #$20 : lda #!A_LOGO_TILES_BANK : sta !TMP0
    rep #$30 : lda.w #!A_LOGO_TILES_LEN : ldx.w #!A_LOGO_TILES_OFF : ldy #$7000 : jsr DmaRomToVram
    sep #$20 : lda #!A_BG2_STARS_BANK : sta !TMP0
    rep #$30 : lda.w #!A_BG2_STARS_LEN : ldx.w #!A_BG2_STARS_OFF : ldy #$7A00 : jsr DmaRomToVram
    sep #$20 : lda #!A_BG2_WINAMP_EQ_BANK : sta !TMP0
    rep #$30 : lda.w #!A_BG2_WINAMP_EQ_LEN : ldx.w #!A_BG2_WINAMP_EQ_OFF : ldy #$7D90 : jsr DmaRomToVram

    ; 3. OBJ Odometer Digits ($6000, 192 tiles) + OBJ Band3 ($6C00, sparks+shadow+font8!)
    sep #$20 : lda #!A_OAM_ODOM_BANK : sta !TMP0
    rep #$30 : lda.w #!A_OAM_ODOM_LEN : ldx.w #!A_OAM_ODOM_OFF : ldy #$6000 : jsr DmaRomToVram
    sep #$20 : lda #!A_OAM_BAND3_BANK : sta !TMP0
    rep #$30 : lda.w #!A_OAM_BAND3_LEN : ldx.w #!A_OAM_BAND3_OFF : ldy #$6C00 : jsr DmaRomToVram
    rts

InitWramTables:
    ; Copy static LUTs into WRAM $7E:4000..$7E:58FF (100% RON=1 safe!)
    sep #$20 : lda #!A_SINE256_BANK : sta !TMP0
    rep #$30 : lda.w #256 : ldx.w #!A_SINE256_OFF : ldy.w #!SIN256_WRAM : jsr CopyRomToWram
    ; v8 Zero-Spoiler: load classic 1993 copper/steel decrunch ramp at boot (real mint ramp ignites ONLY at b23 r8!)
    sep #$20 : lda #!A_DECRUNCH_RAMP_BANK : sta !TMP0
    rep #$30 : lda.w #128 : ldx.w #!A_DECRUNCH_RAMP_OFF : ldy.w #!MINT_RAMP_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_SKY_ACT1_BANK : sta !TMP0
    rep #$30 : lda.w #384 : ldx.w #!A_SKY_ACT1_OFF : ldy.w #!SKY_ACT_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_LOGO_COP_BANK : sta !TMP0
    rep #$30 : lda.w #512 : ldx.w #!A_LOGO_COP_OFF : ldy.w #!LOGO_COP_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_COP_BARS_BANK : sta !TMP0
    rep #$30 : lda.w #!A_COP_BARS_LEN : ldx.w #!A_COP_BARS_OFF : ldy.w #!COP_BARS_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_SPEC_BINS_BANK : sta !TMP0
    rep #$30 : lda.w #64 : ldx.w #!A_SPEC_BINS_OFF : ldy.w #!SPEC_BINS_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_TRENCH_SKEW_BANK : sta !TMP0
    rep #$30 : lda.w #136 : ldx.w #!A_TRENCH_SKEW_OFF : ldy.w #!TRENCH_SKEW_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_SHADE_LUT_BANK : sta !TMP0
    rep #$30 : lda.w #512 : ldx.w #!A_SHADE_LUT_OFF : ldy.w #!SHADE_LUT_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_TRENCH_VOFS_BANK : sta !TMP0
    rep #$30 : lda.w #1088 : ldx.w #!A_TRENCH_VOFS_OFF : ldy.w #!TRENCH_VOFS_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_SCR_GRAD_BANK : sta !TMP0
    rep #$30 : lda.w #448 : ldx.w #!A_SCR_GRAD_OFF : ldy.w #!SCR_GRAD_WRAM : jsr CopyRomToWram

    ; Copy pre-mapped greets scroller glyph IDs (140 B) & all 13 v4 centered caption strings (312 B) into WRAM!
    ldx #$0000
.cp_scrt:
    lda.l ScrollerGlyphsData,x : sta.l $7E0000+!SCROLL_TEXT,x
    inx : inx : cpx.w #140 : bne .cp_scrt
    ldx #$0000
.cp_caps:
    lda.l CaptionTilesData,x : sta.l $7E0000+!CAP_STR_BUF,x
    inx : inx : cpx.w #270 : bne .cp_caps

    ; Seed CGRAM_STAGE with Logo Pal (16..31) & OBJ Pal (192..255)!
    sep #$20 : lda #!A_LOGO_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #32 : ldx.w #!A_LOGO_PAL_OFF : ldy.w #!CGRAM_STAGE+32 : jsr CopyRomToWram
    sep #$20 : lda #!A_OBJ_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #128 : ldx.w #!A_OBJ_PAL_OFF : ldy.w #!CGRAM_STAGE+384 : jsr CopyRomToWram
    ; Set CGRAM 190 = pure white ($7FFF) & 191 = bright gold ($53FF)
    lda #$7FFF : sta.l $7E0000+!CGRAM_STAGE+380
    lda #$2F3F : sta.l $7E0000+!CGRAM_STAGE+382
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

; ---- Act Scene / Palette / Anchor / Freeze-Beat VRAM Swap Loaders ----
LoadTeapotPaletteStatic:
    sep #$20 : lda #!A_TEAPOT_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_TEAPOT_PAL_OFF : ldy.w #!CGRAM_STAGE+64 : jsr CopyRomToWram
    lda #$7FFF : sta.l $7E0000+!CGRAM_STAGE+380 ; idx 190 = pure white for single splat!
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

LoadTeapotGbufSetup:
    sep #$20 : lda #!A_TEAPOT_RAMPS_BANK : sta !TMP0
    rep #$30 : lda.w #640 : ldx.w #!A_TEAPOT_RAMPS_OFF : ldy.w #!RAMPS_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_TEAPOT_KIND_BANK : sta !TMP0
    rep #$30 : lda.w #10 : ldx.w #!A_TEAPOT_KIND_OFF : ldy.w #!ALBEDO_KIND_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_ENV_ACT1_BANK : sta !TMP0
    rep #$30 : lda.w #1024 : ldx.w #!A_ENV_ACT1_OFF : ldy.w #!ENV_CHROME_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_ENV_GOLD_ACT1_BANK : sta !TMP0
    rep #$30 : lda.w #1024 : ldx.w #!A_ENV_GOLD_ACT1_OFF : ldy.w #!ENV_GOLD_WRAM : jsr CopyRomToWram
    lda.w #14 : sta !SHADER_AZ
    rts

LoadDigitsGbufSetup:
    sep #$20 : lda #!A_DIGITS_RAMPS_BANK : sta !TMP0
    rep #$30 : lda.w #640 : ldx.w #!A_DIGITS_RAMPS_OFF : ldy.w #!RAMPS_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_DIGITS_KIND_BANK : sta !TMP0
    rep #$30 : lda.w #10 : ldx.w #!A_DIGITS_KIND_OFF : ldy.w #!ALBEDO_KIND_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_ENV_ACT4_BANK : sta !TMP0
    rep #$30 : lda.w #1024 : ldx.w #!A_ENV_ACT4_OFF : ldy.w #!ENV_CHROME_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_ENV_GOLD_ACT4_BANK : sta !TMP0
    rep #$30 : lda.w #1024 : ldx.w #!A_ENV_GOLD_ACT4_OFF : ldy.w #!ENV_GOLD_WRAM : jsr CopyRomToWram
    lda.w #6 : sta !SHADER_AZ
    rts

WaitSwapIdle:
    rep #$20
.wsi: lda !SWAP_ACTIVE : beq .wsi_ok : wai : bra .wsi
.wsi_ok: rts

; ForceFullBg1Clear: Guarantee BOTH VRAM FB A & FB B + Cart SRAM FB_BASE clear all 20x16 tiles!
; v12.3: Sets HIDE_BG1_FLIP = 2 if an old scene's DMA/flip is still in flight (1 otherwise) -> ZERO stale scene ghost!
ForceFullBg1Clear:
    rep #$20
    lda !DMA_ACTIVE : ora !FLIP_READY : ora !DMA_PENDING : bne .ff_2
    lda #$0001 : bra .ff_st
.ff_2:
    lda #$0002
.ff_st:
    sta !HIDE_BG1_FLIP
    stz !BUF_A_MINTX : stz !BUF_B_MINTX : stz !BUF_A_MINTY : stz !BUF_B_MINTY
    lda.w #19 : sta !BUF_A_MAXTX : sta !BUF_B_MAXTX
    lda.w #15 : sta !BUF_A_MAXTY : sta !BUF_B_MAXTY
    lda.w #0  : sta.l $700000+!V_MIN_TX : sta.l $700000+!V_MIN_TY
    lda.w #19 : sta.l $700000+!V_MAX_TX
    lda.w #15 : sta.l $700000+!V_MAX_TY
    rts

LoadAct1SkyAndLogo:
    jsr WaitSwapIdle
    ; v10: Re-upload WRONG DECADE logo tiles ($7000) since 2D pixel-art Teapot used $7000 during b2..b4!
    sep #$20 : lda #!A_LOGO_TILES_BANK : sta !TMP0
    rep #$30 : lda.w #!A_LOGO_TILES_LEN : ldx.w #!A_LOGO_TILES_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    lda.w #!VRAM_SWAP_BUF : sta !SWAP_SRC : lda #$7000 : sta !SWAP_VRAM_DST
    lda.w #!A_LOGO_TILES_LEN : sta !SWAP_BYTES_REM : lda #$0001 : sta !SWAP_ACTIVE
    jsr WaitSwapIdle
    sep #$20 : lda #!A_SKY_ACT1_BANK : sta !TMP0
    rep #$30 : lda.w #384 : ldx.w #!A_SKY_ACT1_OFF : ldy.w #!SKY_ACT_WRAM : jsr CopyRomToWram
    ; Load copper wireframe cyber-mountain ridge palette (BG2 Pal 0) + snapshot to !BG2_BASE_PAL for v12.9 Pouet CGRAM pulse!
    sep #$20 : lda #!A_BG2_RIDGE_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #30 : ldx.w #!A_BG2_RIDGE_PAL_OFF+2 : ldy.w #!CGRAM_STAGE+2 : jsr CopyRomToWram
    sep #$20 : lda #!A_BG2_RIDGE_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #32 : ldx.w #!A_BG2_RIDGE_PAL_OFF : ldy.w #!BG2_BASE_PAL : jsr CopyRomToWram
    jsr SetEqPalCopper
    sep #$20 : lda #!A_BG2_RIDGE_BANK : sta !TMP0
    rep #$30 : lda.w #!A_BG2_RIDGE_LEN : ldx.w #!A_BG2_RIDGE_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    lda.w #!VRAM_SWAP_BUF : sta !SWAP_SRC : lda #$7A00 : sta !SWAP_VRAM_DST
    lda.w #!A_BG2_RIDGE_LEN : sta !SWAP_BYTES_REM : lda #$0001 : sta !SWAP_ACTIVE
    jsr WaitSwapIdle
    ; Stage 4 KB BG2 tilemap: 512 px scrolling wireframe ridge + WRONG DECADE logo on BOTH halves @ rows 2..6!
    sep #$20 : lda #!A_BG2_RIDGE_MAP_BANK : sta !TMP0
    rep #$30 : lda.w #4096 : ldx.w #!A_BG2_RIDGE_MAP_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    ; v10 Bugfix #3: Zero BG2 rows 19..21 (both 32x32 halves) so ZERO mountain tiles collide with Act V Winamp EQ!
    ldx #$0000 : lda #$0000
.clr_a5_eq:
    sta.l $7E0000+!VRAM_SWAP_BUF+1216,x ; screen 0 rows 19..21 (192 B)
    sta.l $7E0000+!VRAM_SWAP_BUF+3264,x ; screen 1 rows 19..21 (192 B)
    inx : inx : cpx.w #192 : bne .clr_a5_eq
    sep #$20 : lda #!A_LOGO_MAP_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_LOGO_MAP_OFF : ldy.w #!VRAM_SWAP_BUF+128 : jsr CopyRomToWram
    sep #$20 : lda #!A_LOGO_MAP_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_LOGO_MAP_OFF : ldy.w #!VRAM_SWAP_BUF+2176 : jsr CopyRomToWram
    jsr RestoreLogoBg2Pal
    jsr ArmSwapToBg2Map
    rts

UploadBg2StarsMap:
    jsr WaitSwapIdle
    sep #$20 : lda #!A_BG2_STARS_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #30 : ldx.w #!A_BG2_STARS_PAL_OFF+2 : ldy.w #!CGRAM_STAGE+2 : jsr CopyRomToWram
    lda #$0001 : sta !PAL_UPLOAD_REQ
    ; Re-upload stars tiles into $7A00 (char 160+) cleanly after wireframe mountain ridge or blueprint!
    sep #$20 : lda #!A_BG2_STARS_BANK : sta !TMP0
    rep #$30 : lda.w #!A_BG2_STARS_LEN : ldx.w #!A_BG2_STARS_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    lda.w #!VRAM_SWAP_BUF : sta !SWAP_SRC : lda #$7A00 : sta !SWAP_VRAM_DST
    lda.w #!A_BG2_STARS_LEN : sta !SWAP_BYTES_REM : lda #$0001 : sta !SWAP_ACTIVE
    jsr WaitSwapIdle
    sep #$20 : lda #!A_BG2_STARS_MAP_BANK : sta !TMP0
    rep #$30 : lda.w #4096 : ldx.w #!A_BG2_STARS_MAP_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    jsr StampScopeToSwapBuf
    jsr LoadWinampBg2Pal
    lda.w #!VRAM_SWAP_BUF : sta !SWAP_SRC
    lda #$5800 : sta !SWAP_VRAM_DST
    lda.w #4096 : sta !SWAP_BYTES_REM
    lda #$0001 : sta !SWAP_ACTIVE
    rts

; LoadBg2VisOnlyMap: Clear BG2 map cleanly + stamp 96x16 Scope tiles (for Fission b2 & Kaleido b26-27!)
LoadBg2VisOnlyMap:
    jsr WaitSwapIdle
    jsr ClearSwapBuf2KB
    jsr StampScopeToSwapBuf
    jsr LoadWinampBg2Pal
    jsr ArmSwapToBg2Map
    rts

; StampScopeToSwapBuf: v12 Balanced Top Header (rows 2..4 cleared, Scope in rows 3..4 = y=24..39 -> crisp 8px top margin!):
;   Pre-Twist Acts I-III (SPC_BAR < 29): CENTERED @ cols 10..20 (x=80..167, symmetric balance!)
;   Post-Twist Act IV    (SPC_BAR >= 29): RIGHT-ALIGNED @ cols 19..29 (x=152..239 beside Top-Left Piano Roll!)
StampScopeToSwapBuf:
    rep #$30
    ldx #$0000 : lda #$0000
.ss_clr:
    sta.l $7E0000+!VRAM_SWAP_BUF+128,x ; clear rows 2..4 (192 B = 96 tiles, y=16..39) cleanly!
    inx : inx : cpx.w #192 : bne .ss_clr
    lda !SPC_BAR : cmp.w #29 : bcs .ss_right
    ; Centered (cols 10..20): row 3 = 192+20 = 212, row 4 = 256+20 = 276!
    ldx.w #212 : bra .ss_stamp
.ss_right:
    ; Right-aligned (cols 19..29): row 3 = 192+38 = 230, row 4 = 256+38 = 294!
    ldx.w #230
.ss_stamp:
    ldy #$0000
    lda.w #$24E8             ; char 232..242, BG2 Pal 1, Prio 1!
.ss_top:
    sta.l $7E0000+!VRAM_SWAP_BUF,x
    inc a : inx : inx : iny : cpy.w #11 : bne .ss_top
    txa : clc : adc.w #42 : tax ; advance to exact same starting col on next row (+64 - 22 = +42)!
    ldy #$0000
    lda.w #$24F3             ; char 243..253, BG2 Pal 1, Prio 1!
.ss_bot:
    sta.l $7E0000+!VRAM_SWAP_BUF,x
    inc a : inx : inx : iny : cpy.w #11 : bne .ss_bot
    rts

; LoadWinampBg2Pal / RestoreLogoBg2Pal: Switch BG2 Pal 1 (CGRAM 16..31) between Winamp Fire/Scope & WRONG DECADE Logo!
; (OBJ Pal 6 Gold & Pal 7 Mint from harmonized obj_pal.bin stay untouched for v5 Live Piano Roll!)
LoadWinampBg2Pal:
    sep #$20 : lda #!A_BG2_WINAMP_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #32 : ldx.w #!A_BG2_WINAMP_PAL_OFF : ldy.w #!CGRAM_STAGE+32 : jsr CopyRomToWram
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

RestoreLogoBg2Pal:
    sep #$20 : lda #!A_LOGO_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #32 : ldx.w #!A_LOGO_PAL_OFF : ldy.w #!CGRAM_STAGE+32 : jsr CopyRomToWram
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

StageBg2GridSwap:
    jsr WaitSwapIdle
    ; Freeze-Beat #1: swap BG2 neon grid tiles into char 160 ($7A00) while FB DMA is idle!
    sep #$20 : lda #!A_BG2_GRID_BANK : sta !TMP0
    rep #$30 : lda.w #!A_BG2_GRID_LEN : ldx.w #!A_BG2_GRID_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    lda.w #!VRAM_SWAP_BUF : sta !SWAP_SRC
    lda #$7A00 : sta !SWAP_VRAM_DST
    lda.w #!A_BG2_GRID_LEN : sta !SWAP_BYTES_REM
    lda #$0001 : sta !SWAP_ACTIVE
    rts

FinalizeAct2GridAndBunnyPal:
    ; v12.7 Fix #1 + v12.9 Upgrade #7: ZERO blank gap! Load Lush Vaporwave Twilight-to-Magenta Sky -> !SKY_ACT_WRAM,
    ; snapshot bg2_grid_pal -> !BG2_BASE_PAL for 60 FPS twinkling windows + kick-pulsing grid, then stage bunny_pal!
    jsr WaitSwapIdle
    rep #$30
    ldx #$0000 : ldy #$0000
.vw_sky_cp:
    lda.l VaporwaveSkyLut,x
    phx : tyx : sta.l $7E0000+!SKY_ACT_WRAM,x : plx
    inx : inx
    tya : clc : adc.w #6 : tay
    cpx.w #128 : bne .vw_sky_cp
    lda #$0001 : sta !H_DIRTY
    jsr ClearSwapBuf2KB
    jsr PreserveWinampInSwapBuf
    jsr ArmSwapToBg2Map
    jsr WaitSwapIdle
    jsr StageBg2GridSwap
    jsr WaitSwapIdle
    sep #$20 : lda #!A_BG2_GRID_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #30 : ldx.w #!A_BG2_GRID_PAL_OFF+2 : ldy.w #!CGRAM_STAGE+2 : jsr CopyRomToWram
    sep #$20 : lda #!A_BG2_GRID_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #32 : ldx.w #!A_BG2_GRID_PAL_OFF : ldy.w #!BG2_BASE_PAL : jsr CopyRomToWram
    ; Keep CGRAM_STAGE+64 = teapot_pal during !PAL_UPLOAD_REQ so BG1 Teapot has ZERO 1-frame palette flash!
    sep #$20 : lda #!A_TEAPOT_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_TEAPOT_PAL_OFF : ldy.w #!LSD_PAL_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_TEAPOT_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_TEAPOT_PAL_OFF : ldy.w #!CGRAM_STAGE+64 : jsr CopyRomToWram
    ; Set OBJ Pal 4 shadow entries (193=inner, 194=edge) to deep dark values for HALF-ADD drop shadow!
    lda #$0421 : sta.l $7E0000+!CGRAM_STAGE+386
    lda #$1084 : sta.l $7E0000+!CGRAM_STAGE+388
    lda #$0001 : sta !PAL_UPLOAD_REQ
    sep #$20 : lda #!A_BG2_GRID_MAP_BANK : sta !TMP0
    rep #$30 : lda.w #4096 : ldx.w #!A_BG2_GRID_MAP_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    jsr StampScopeToSwapBuf
    jsr PreserveWinampInSwapBuf
    jsr LoadWinampBg2Pal
    jsr SetOdom1994                  ; Atomic: 1994 locks & rebuilds OAM immediately before cyan skyline swaps in!
    jsl $7E0208                      ; WramBuildOam immediately so even odd VBlanks NEVER show stale 1975!
    lda.w #!VRAM_SWAP_BUF : sta !SWAP_SRC
    lda #$5800 : sta !SWAP_VRAM_DST
    lda.w #4096 : sta !SWAP_BYTES_REM
    lda #$0001 : sta !SWAP_ACTIVE
    jsr WaitSwapIdle
    ; Now that BG2+OBJ pal upload completed with teapot_pal intact, stage 144-color bunny_pal -> !CGRAM_STAGE+64 for SHADER_EN=6!
    sep #$20 : lda #!A_BUNNY_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_BUNNY_PAL_OFF : ldy.w #!CGRAM_STAGE+64 : jsr CopyRomToWram
    rts

; v12.9 Upgrade #7: 64-band Lush Vaporwave Twilight -> Electric Purple -> Hot Magenta-Pink Horizon -> Dark Indigo Floor (BGR555)
; Band i covers scanlines 16 + i*3 .. 18 + i*3 (0..15 zenith/stars, 16..27 sun/spires, 28..41 skyscrapers/horizon glow, 42..63 floor!)
VaporwaveSkyLut:
    dw $1422, $1422, $1823, $1823, $1C23, $1C23, $2024, $2024  ; 0..7   (y=16..39: midnight indigo zenith)
    dw $2444, $2444, $2845, $2845, $2C45, $2C45, $3046, $3046  ; 8..15  (y=40..63: deep twilight violet + stars)
    dw $3047, $3448, $3449, $384A, $384B, $3C4C, $3C6D, $406E  ; 16..23 (y=64..87: electric royal purple behind sun!)
    dw $406F, $4470, $4471, $4872, $4873, $4874, $4C95, $5096  ; 24..31 (y=88..111: glowing violet -> orchid magenta)
    dw $50B7, $50B8, $54D8, $58D9, $58DA, $58FB, $5CFC, $611D  ; 32..39 (y=112..135: hot vaporwave magenta-pink behind towers!)
    dw $611E, $699F, $2C48, $2847, $2446, $2025, $1C24, $1823  ; 40..47 (y=136..159: blazing horizon crest -> crisp dark grid floor!)
    dw $1422, $1422, $1422, $1022, $1022, $1022, $1022, $1022  ; 48..55 (y=160..183: deep midnight floor for neon rails!)
    dw $0C01, $0C01, $0C01, $0C01, $0C01, $0801, $0801, $0801  ; 56..63 (y=184..207: clean dark backdrop under Winamp EQ!)

LoadMorphPalette:
    ; v12.7: Stage 144-color bunny_pal -> !LSD_PAL_WRAM AND endo_molten_pal -> !CGRAM_STAGE+64
    ; for zero-pop RGB555 crossfade (SHADER_EN=6) across b19 (Bunny -> Blazing Molten T-800 w/ crimson eyes 184..191)!
    sep #$20 : lda #!A_BUNNY_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_BUNNY_PAL_OFF : ldy.w #!LSD_PAL_WRAM : jsr CopyRomToWram
    sep #$20 : lda #!A_ENDO_MOLTEN_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_ENDO_MOLTEN_PAL_OFF : ldy.w #!CGRAM_STAGE+64 : jsr CopyRomToWram
    ldx #$0000
.lmp_cp:
    lda.l $7E0000+!LSD_PAL_WRAM,x : sta.l $7E0000+!CGRAM_BG1_SHADED,x
    inx : inx : cpx.w #288 : bne .lmp_cp
.lmp_ey:
    lda.l $7E0000+!CGRAM_STAGE+64,x : sta.l $7E0000+!CGRAM_BG1_SHADED,x
    inx : inx : cpx.w #320 : bne .lmp_ey
    lda #$0001 : sta !BG1_PAL_REQ
    rts

LoadEndoMoltenAndChrome:
    ; v12.4: Stage T2 Mirror Chrome (endo_pal -> !CGRAM_STAGE+64) + Blazing Molten Goo (endo_molten_pal -> !LSD_PAL_WRAM)!
    sep #$20 : lda #!A_ENDO_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_ENDO_PAL_OFF : ldy.w #!CGRAM_STAGE+64 : jsr CopyRomToWram
    sep #$20 : lda #!A_ENDO_MOLTEN_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_ENDO_MOLTEN_PAL_OFF : ldy.w #!LSD_PAL_WRAM : jsr CopyRomToWram
    ; Also prime !CGRAM_BG1_SHADED immediately with molten magma so b20 frame 0 starts 100% fiery goo!
    ldx #$0000
.lem_cp:
    lda.l $7E0000+!LSD_PAL_WRAM,x : sta.l $7E0000+!CGRAM_BG1_SHADED,x
    inx : inx : cpx.w #320 : bne .lem_cp
    lda #$0001 : sta !BG1_PAL_REQ
    rts

LoadEndoQuenchPalette:
    ; v12.5: Load dual-state 3D Cryo-Laser Quench palette (32..103 Chrome, 104..175 Molten, 176..183 Cyan/White Plasma, 184..191 Eyes!)
    sep #$20 : lda #!A_ENDO_QUENCH_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_ENDO_QUENCH_PAL_OFF : ldy.w #!CGRAM_STAGE+64 : jsr CopyRomToWram
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

; SpawnCryoLaserSparks: Emit 2 bright electric-cyan/white plasma sparks shooting LEFT & RIGHT off (128 +- 32, LASER_SY)!
SpawnCryoLaserSparks:
    rep #$30
    lda !LASER_SY : cmp.w #52 : bcc .scs_ret
    cmp.w #148 : bcs .scs_ret
    ldx #$0000
.scs_f0:
    lda.l $7E0000+!SPARKS_RAM,x : and #$00FF : beq .scs_m0
    txa : clc : adc.w #8 : tax : cpx.w #88 : bne .scs_f0
    rts
.scs_m0:
    ; Leftward laser-cut welder spark from (94, LASER_SY), vx=-24 ($E8), life=18, snappy outward/downward arc (vy=-$0060)!
    lda !TEL_VBLANKS : and #$0007 : asl a : asl a : asl a : sta !TMP3
    lda.w #$E812 : sta.l $7E0000+!SPARKS_RAM+0,x
    lda.w #$5E00 : sta.l $7E0000+!SPARKS_RAM+2,x
    lda !LASER_SY : xba : sta.l $7E0000+!SPARKS_RAM+4,x
    lda.w #$FFA0 : sec : sbc !TMP3 : sta.l $7E0000+!SPARKS_RAM+6,x
    ; Rightward laser-cut welder spark from (158, LASER_SY), vx=+24 ($18), life=18, vy=-$0050
    txa : clc : adc.w #8 : tax
    lda.w #$1812 : sta.l $7E0000+!SPARKS_RAM+0,x
    lda.w #$9E00 : sta.l $7E0000+!SPARKS_RAM+2,x
    lda !LASER_SY : xba : sta.l $7E0000+!SPARKS_RAM+4,x
    lda.w #$FFB0 : sec : sbc !TMP3 : sta.l $7E0000+!SPARKS_RAM+6,x
.scs_ret:
    rts

; ClearSparksPool: v12.9 Atomically clear all active spark slots on scene/mode transitions (ZERO lingering ember->green dot!)
ClearSparksPool:
    rep #$30 : ldx #$0000 : lda #$0000
.csp_lp:
    sta.l $7E0000+!SPARKS_RAM,x : inx : inx : cpx.w #96 : bne .csp_lp
    rts

; SpawnMoltenEmber: Emit 1 rising hot copper-gold ember tightly off the cooling T-800 skull into !SPARKS_RAM!
SpawnMoltenEmber:
    rep #$30
    ldx #$0000
.sme_find:
    lda.l $7E0000+!SPARKS_RAM,x : and #$00FF : beq .sme_mk
    txa : clc : adc.w #8 : tax : cpx.w #96 : bne .sme_find
    rts
.sme_mk:
    ; Pseudo-random horizontal offset strictly inside T-800 skull [96..159] & y in [112..143], gentle sway, life = 22!
    lda !TEL_VBLANKS : asl a : clc : adc !TEL_VBLANKS : clc : adc !SPC_ROW : sta !TMP3
    ; vx_s8 in [-8..+7] (tight thermal drift around skull!), life = 22 ($16)
    and #$000F : sec : sbc.w #8 : xba : and #$FF00 : ora #$0016
    sta.l $7E0000+!SPARKS_RAM+0,x
    ; x_q8 = (96 + ((TMP3*5) & 63)) << 8  (strictly x in [96..159]!)
    lda !TMP3 : asl a : asl a : clc : adc !TMP3 : and #$003F : clc : adc.w #96 : xba
    sta.l $7E0000+!SPARKS_RAM+2,x
    ; y_q8 = (112 + ((TMP3*3) & 31)) << 8 (strictly y in [112..143]!)
    lda !TMP3 : asl a : clc : adc !TMP3 : and #$001F : clc : adc.w #112 : xba
    sta.l $7E0000+!SPARKS_RAM+4,x
    ; vy_q8 = -$0100 (smooth upward drift, dies cleanly before y < 52!)
    lda.w #$FF00 : sta.l $7E0000+!SPARKS_RAM+6,x
    rts

LoadDigitsMorphPalette:
    sep #$20 : lda #!A_DIGITS_MORPH_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_DIGITS_MORPH_PAL_OFF : ldy.w #!CGRAM_STAGE+64 : jsr CopyRomToWram
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

LoadEndoPalette:
    sep #$20 : lda #!A_ENDO_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_ENDO_PAL_OFF : ldy.w #!CGRAM_STAGE+64 : jsr CopyRomToWram
    ; v12.2: Keep native endo_pal CGRAM 184..191 intact (190=$6F7F, 191=$7FFF white-hot T-800 eye pupils!)
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

; StageEndoPaletteOnFlip / StageBunnyPaletteOnFlip / StageTeapotPaletteOnFlip:
;   v12.7 Fix #5: Stage 320 B BG1 palette -> !DEFER_PAL_BUF and arm !DEFER_PAL_FLIP (1 or 2 if DMA/flip in flight)
;   so CGRAM 32..191 swaps ATOMICALLY inside .do_flip on the exact VBlank the new scene's FB appears!
ArmDeferPalFlip:
    rep #$20
    lda #$0001 : sta !DEFER_PAL_ARM  ; Race-free: StageDirtyRectToWram promotes -> !DEFER_PAL_FLIP for THIS exact new frame!
    rts

StageEndoPaletteOnFlip:
    sep #$20 : lda #!A_ENDO_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_ENDO_PAL_OFF : ldy.w #!DEFER_PAL_BUF : jsr CopyRomToWram
    jmp ArmDeferPalFlip

StageEndoQuenchPaletteOnFlip:
    sep #$20 : lda #!A_ENDO_QUENCH_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_ENDO_QUENCH_PAL_OFF : ldy.w #!DEFER_PAL_BUF : jsr CopyRomToWram
    jmp ArmDeferPalFlip

StageBunnyPaletteOnFlip:
    sep #$20 : lda #!A_BUNNY_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_BUNNY_PAL_OFF : ldy.w #!DEFER_PAL_BUF : jsr CopyRomToWram
    jmp ArmDeferPalFlip

StageTeapotPaletteOnFlip:
    sep #$20 : lda #!A_TEAPOT_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_TEAPOT_PAL_OFF : ldy.w #!DEFER_PAL_BUF : jsr CopyRomToWram
    jmp ArmDeferPalFlip

LoadBunnyPaletteOnly:
    sep #$20 : lda #!A_BUNNY_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_BUNNY_PAL_OFF : ldy.w #!CGRAM_STAGE+64 : jsr CopyRomToWram
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

LoadBg2Blueprint:
    sep #$20 : lda #!A_BG2_BP_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #30 : ldx.w #!A_BG2_BP_PAL_OFF+2 : ldy.w #!CGRAM_STAGE+2 : jsr CopyRomToWram
    lda #$0001 : sta !PAL_UPLOAD_REQ
    ; Wait any prior swap, copy blueprint tiles ($7A00) then map ($5800)
.wbp: lda !SWAP_ACTIVE : beq .wbp_go : wai : bra .wbp
.wbp_go:
    sep #$20 : lda #!A_BG2_BP_BANK : sta !TMP0
    rep #$30 : lda.w #!A_BG2_BP_LEN : ldx.w #!A_BG2_BP_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    lda.w #!VRAM_SWAP_BUF : sta !SWAP_SRC : lda #$7A00 : sta !SWAP_VRAM_DST
    lda.w #!A_BG2_BP_LEN : sta !SWAP_BYTES_REM : lda #$0001 : sta !SWAP_ACTIVE
.wbp2: lda !SWAP_ACTIVE : beq .wbp2_go : wai : bra .wbp2
.wbp2_go:
    sep #$20 : lda #!A_BG2_BP_MAP_BANK : sta !TMP0
    rep #$30 : lda.w #4096 : ldx.w #!A_BG2_BP_MAP_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    jsr StampScopeToSwapBuf
    jsr LoadWinampBg2Pal
    lda.w #!VRAM_SWAP_BUF : sta !SWAP_SRC : lda #$5800 : sta !SWAP_VRAM_DST
    lda.w #4096 : sta !SWAP_BYTES_REM : lda #$0001 : sta !SWAP_ACTIVE
    rts

LoadDragon1024Palette:
    sep #$20 : lda #!A_DRAGON1024_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_DRAGON1024_PAL_OFF : ldy.w #!CGRAM_STAGE+64 : jsr CopyRomToWram
    ; Ensure laser cut edge indices 190 (white) & 191 (gold) are bright!
    lda #$7FFF : sta.l $7E0000+!CGRAM_STAGE+380
    lda #$36BF : sta.l $7E0000+!CGRAM_STAGE+382
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

StageObjFont16Swap:
    jsr WaitSwapIdle
    ; Freeze-Beat #2: swap 16x16 greets font into OBJ tiles 0..159 ($6000, 5 KB) while FB frozen!
    sep #$20 : lda #!A_OAM_FONT16_BANK : sta !TMP0
    rep #$30 : lda.w #!A_OAM_FONT16_LEN : ldx.w #!A_OAM_FONT16_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    lda.w #!VRAM_SWAP_BUF : sta !SWAP_SRC
    lda #$6000 : sta !SWAP_VRAM_DST
    lda.w #!A_OAM_FONT16_LEN : sta !SWAP_BYTES_REM
    lda #$0001 : sta !SWAP_ACTIVE
    rts

LoadKaleidoPalette:
    sep #$20 : lda #!A_KALEIDO_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_KALEIDO_PAL_OFF : ldy.w #!CGRAM_STAGE+64 : jsr CopyRomToWram
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

LoadAct4LsdPalettes:
    ; Load T-800 endo_pal -> !CGRAM_STAGE+64 AND kaleido_pal -> !LSD_PAL_WRAM for smooth Chrome->Acid crossfade!
    sep #$20 : lda #!A_ENDO_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_ENDO_PAL_OFF : ldy.w #!CGRAM_STAGE+64 : jsr CopyRomToWram
    sep #$20 : lda #!A_KALEIDO_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_KALEIDO_PAL_OFF : ldy.w #!LSD_PAL_WRAM : jsr CopyRomToWram
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

; ---- v8 Plot Twist & OH SHIT Helpers ----
; SendSpcVoiceMask(8-bit A = mask: $00=dead silence, $FF=all 8 voices ON via CMD_SET_CTRL $07!)
SendSpcVoiceMask:
    sep #$20
    sta $2142                ; A2 = voice_mask
    stz $2141                ; A1 = trans_offset (0)
    stz $2143                ; A3 = 0
    lda #$07                 ; CMD_SET_CTRL
    jsl $7E0210              ; WramSpcSendCmd
    rep #$30
    rts

; LoadTwistCard1: Load bg2_twist_tiles -> $7000 (chars 0..139), bg2_twist1_map -> $5800, bg2_twist_pal -> BG2 Pal 0!
; v11: Start Pal 0 at alpha=0 & preserve live Winamp rows 23..25 in swap buffer -> ZERO Winamp dip/blink!
LoadTwistCard1:
    jsr WaitSwapIdle
    ldx.w #2 : lda.w #0 : jsr SetTwistLineFade
    jsr LoadWinampBg2Pal
    sep #$20 : lda #!A_BG2_TWIST_TILES_BANK : sta !TMP0
    rep #$30 : lda.w #!A_BG2_TWIST_TILES_LEN : ldx.w #!A_BG2_TWIST_TILES_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    lda.w #!VRAM_SWAP_BUF : sta !SWAP_SRC : lda #$7000 : sta !SWAP_VRAM_DST
    lda.w #!A_BG2_TWIST_TILES_LEN : sta !SWAP_BYTES_REM : lda #$0001 : sta !SWAP_ACTIVE
    jsr WaitSwapIdle
    jsr ClearSwapBuf2KB
    sep #$20 : lda #!A_BG2_TWIST1_MAP_BANK : sta !TMP0
    rep #$30 : lda.w #!A_BG2_TWIST1_MAP_LEN : ldx.w #!A_BG2_TWIST1_MAP_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    jsr PreserveWinampInSwapBuf
    jsr ArmSwapToBg2Map
    rts

; PreserveWinampInSwapBuf: Copy live 192 B !WINAMP_MAP into BG2 swap buffer rows 23..25 (+1472) so Winamp NEVER blinks!
PreserveWinampInSwapBuf:
    rep #$30 : ldx #$0000
.pwb_lp:
    lda.l $7E0000+!WINAMP_MAP,x : sta.l $7E0000+!VRAM_SWAP_BUF+1472,x
    inx : inx : cpx.w #192 : bne .pwb_lp
    rts

; LoadTeapot2dCard: v12.2 Load bg2_teapot2d ($7000 tiles, $5800 map) with Pal 0 ZEROED (#0000)
; so the 60 FPS Studio-Spotlight Reveal blooms smoothly out of total pitch-black darkness!
LoadTeapot2dCard:
    jsr WaitSwapIdle
    ; Zero CGRAM 1..15 to pure #000000 BEFORE uploading map so teapot starts 100% dark!
    rep #$30 : ldx #$0002 : lda #$0000
.tp2z:
    sta.l $7E0000+!CGRAM_STAGE,x : inx : inx : cpx.w #32 : bne .tp2z
    lda #$0001 : sta !PAL_UPLOAD_REQ
    sep #$20 : lda #!A_BG2_TP2D_TILES_BANK : sta !TMP0
    rep #$30 : lda.w #!A_BG2_TP2D_TILES_LEN : ldx.w #!A_BG2_TP2D_TILES_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    lda.w #!VRAM_SWAP_BUF : sta !SWAP_SRC : lda #$7000 : sta !SWAP_VRAM_DST
    lda.w #!A_BG2_TP2D_TILES_LEN : sta !SWAP_BYTES_REM : lda #$0001 : sta !SWAP_ACTIVE
    jsr WaitSwapIdle
    jsr ClearSwapBuf2KB
    sep #$20 : lda #!A_BG2_TP2D_MAP_BANK : sta !TMP0
    rep #$30 : lda.w #!A_BG2_TP2D_MAP_LEN : ldx.w #!A_BG2_TP2D_MAP_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    jsr ArmSwapToBg2Map
    rts

; UpdateTeapot2dSpotlight(A = t in 0..136 VBlanks across b2 r0..b3 r6):
;   v12.2 60 FPS Progressive 3D Studio-Spotlight Reveal from pure #000000 darkness -> full cel-shaded Teapot!
;   Staggers each palette index (specular crescent + copper top -> sunlit face -> mid body -> underside -> outline)!
UpdateTeapot2dSpotlight:
    rep #$30
    sta !TMP0                ; TMP0 = t (0..136)
    ldx #$0002               ; byte offset 2..30 (indices 1..15)
.tsp_lp:
    lda !TMP0 : sec : sbc.l TeapotLightStartLut,x
    bpl .tsp_pos
    lda #$0000 : bra .tsp_st ; Still in pitch-black darkness!
.tsp_pos:
    lsr a                    ; smooth 32-VBlank ramp (0..16)
    cmp.w #16 : bcc .tsp_sc
    ; Full 100% lit color
    lda.l (!A_BG2_TP2D_PAL_BANK<<16)+!A_BG2_TP2D_PAL_OFF,x : bra .tsp_st
.tsp_sc:
    sta !TMP1                ; alpha (0..15)
    lda.l (!A_BG2_TP2D_PAL_BANK<<16)+!A_BG2_TP2D_PAL_OFF,x : sta !TMP2
    ; Scale R (bits 0..4) from #000000
    and #$001F
    sep #$20 : sta $4202 : lda !TMP1 : sta $4203 : nop : nop : nop : nop
    rep #$20 : lda $4216 : lsr a : lsr a : lsr a : lsr a : sta !TMP3
    ; Scale G (bits 5..9)
    lda !TMP2 : lsr a : lsr a : lsr a : lsr a : lsr a : and #$001F
    sep #$20 : sta $4202 : lda !TMP1 : sta $4203 : nop : nop : nop : nop
    rep #$20 : lda $4216 : asl a : and #$03E0 : ora !TMP3 : sta !TMP3
    ; Scale B (bits 10..14)
    lda !TMP2 : xba : lsr a : lsr a : and #$001F
    sep #$20 : sta $4202 : lda !TMP1 : sta $4203 : nop : nop : nop : nop
    rep #$20 : lda $4216 : asl a : asl a : asl a : asl a : asl a : asl a : and #$7C00 : ora !TMP3
.tsp_st:
    sta.l $7E0000+!CGRAM_STAGE,x
    inx : inx : cpx.w #32 : beq + : jmp .tsp_lp : +
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

; Per-index spotlight start times (VBlanks, each ramps smoothly over 32 VBlanks -> 100% lit by t=132 @ b3 r6!):
;   idx:   0   1    2   3   4   5   6  7   8   9  10  11  12   13   14   15
;   role: bg outl shd2 shd1 mid2 mid1 hi spec csh2 csh1 cmid chi cspec
TeapotLightStartLut:
    dw     0, 100, 100, 88, 72, 52, 28, 4,  88,  72,  52,  28,  4, 100, 100, 100

; LoadTeapotCel2dPal: v12.6 Stage 144-color teapot_pal -> !CGRAM_STAGE+64 & teapot_cel2d_pal -> !LSD_PAL_WRAM + !CGRAM_BG1_SHADED!
;   Enables zero-bleed 5-step RGB555 crossfade (SHADER_EN=6, LSD_PAL_T=0..4) from Cel-2D -> 144-color Smooth Chrome!
LoadTeapotCel2dPal:
    sep #$20 : lda #!A_TEAPOT_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_TEAPOT_PAL_OFF : ldy.w #!CGRAM_STAGE+64 : jsr CopyRomToWram
    sep #$20 : lda #!A_TEAPOT_CEL2D_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_TEAPOT_CEL2D_PAL_OFF : ldy.w #!LSD_PAL_WRAM : jsr CopyRomToWram
    ldx #$0000
.tc2_cp:
    lda.l $7E0000+!LSD_PAL_WRAM,x : sta.l $7E0000+!CGRAM_BG1_SHADED,x
    inx : inx : cpx.w #320 : bne .tc2_cp
    lda #$0001 : sta !BG1_PAL_REQ
    rts

; UpdateTeapot2dGlint(A = sweep_idx 1..15, or 0 = restore exact base palette):
;   v12: Subtle 60 Hz metallic highlight shimmer sweeping once across 2D pixel-art Teapot on b3!
UpdateTeapot2dGlint:
    rep #$30
    sta !TMP0                ; sweep_idx (0=restore, 1..15=glint band)
    ldx #$0002
.t2g_lp:
    lda.l (!A_BG2_TP2D_PAL_BANK<<16)+!A_BG2_TP2D_PAL_OFF,x
    sta !TMP2
    lda !TMP0 : beq .t2g_st
    txa : lsr a : sec : sbc !TMP0
    bpl .t2g_abs : eor #$FFFF : inc a
.t2g_abs:
    cmp.w #2 : bcs .t2g_st
    ; Brighten R, G, B cleanly by +5 (clamped <= 31) for sleek specular glint!
    lda !TMP2 : and #$001F : clc : adc.w #5 : cmp.w #32 : bcc .t2r : lda.w #31
.t2r: sta !TMP3
    lda !TMP2 : lsr a : lsr a : lsr a : lsr a : lsr a : and #$001F
    clc : adc.w #5 : cmp.w #32 : bcc .t2g : lda.w #31
.t2g: asl a : asl a : asl a : asl a : asl a : ora !TMP3 : sta !TMP3
    lda !TMP2 : xba : lsr a : lsr a : and #$001F
    clc : adc.w #5 : cmp.w #32 : bcc .t2b : lda.w #31
.t2b: asl a : asl a : xba : ora !TMP3 : sta !TMP2
.t2g_st:
    lda !TMP2 : sta.l $7E0000+!CGRAM_STAGE,x
    inx : inx : cpx.w #32 : bne .t2g_lp
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

; LoadTeapotFlat2dPal: v9 flat 2-tone matte cel Teapot palette -> CGRAM_STAGE+64 AND LSD_PAL_WRAM!
LoadTeapotFlat2dPal:
    sep #$20 : lda #!A_TEAPOT_FLAT2D_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_TEAPOT_FLAT2D_PAL_OFF : ldy.w #!CGRAM_STAGE+64 : jsr CopyRomToWram
    sep #$20 : lda #!A_TEAPOT_FLAT2D_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_TEAPOT_FLAT2D_PAL_OFF : ldy.w #!LSD_PAL_WRAM : jsr CopyRomToWram
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

; SetTwistLineFade(X = CGRAM_STAGE dest offset [2=Pal0, 66=Pal2, 98=Pal3], A = alpha 0..16):
;   Silky 60 FPS per-channel BGR555 fade-in of one BG2 Twist Card 2 line (#791)!
SetTwistLineFade:
    rep #$30
    sta !TMP0                ; alpha (0..16)
    stx !TMP1                ; dst offset in !CGRAM_STAGE
    ldy #$0002               ; src offset in bg2_twist_pal.bin (entries 1..15)
.stf_lp:
    lda !TMP0 : bne + : jmp .stf_zero : +
    cmp.w #16 : bcc + : jmp .stf_full : +
    ; Read BGR555 from bg2_twist_pal.bin
    tyx
    lda.l (!A_BG2_TWIST_PAL_BANK<<16)+!A_BG2_TWIST_PAL_OFF,x
    sta !TMP2
    ; Scale R (bits 0..4), clamped >= backdrop R=1 so alpha=0..1 never casts a black silhouette on $0821!
    and #$001F
    sep #$20 : sta $4202 : lda !TMP0 : sta $4203 : nop : nop : nop : nop
    rep #$20 : lda $4216 : lsr a : lsr a : lsr a : lsr a
    cmp.w #1 : bcs .sr_ok : lda.w #1
.sr_ok:
    sta !TMP3
    ; Scale G (bits 5..9), clamped >= backdrop G=1 ($0020)
    lda !TMP2 : lsr a : lsr a : lsr a : lsr a : lsr a : and #$001F
    sep #$20 : sta $4202 : lda !TMP0 : sta $4203 : nop : nop : nop : nop
    rep #$20 : lda $4216 : asl a : and #$03E0
    cmp.w #$0020 : bcs .sg_ok : lda.w #$0020
.sg_ok:
    ora !TMP3 : sta !TMP3
    ; Scale B (bits 10..14), clamped >= backdrop B=2 ($0800)
    lda !TMP2 : xba : lsr a : lsr a : and #$001F
    sep #$20 : sta $4202 : lda !TMP0 : sta $4203 : nop : nop : nop : nop
    rep #$20 : lda $4216 : asl a : asl a : asl a : asl a : asl a : asl a : and #$7C00
    cmp.w #$0800 : bcs .sb_ok : lda.w #$0800
.sb_ok:
    ora !TMP3
    bra .stf_st
.stf_zero:
    lda #$0821 : bra .stf_st ; Exact CGRAM 0 midnight-ink backdrop -> 100% invisible before fade-in!
.stf_full:
    tyx : lda.l (!A_BG2_TWIST_PAL_BANK<<16)+!A_BG2_TWIST_PAL_OFF,x
.stf_st:
    ldx !TMP1 : sta.l $7E0000+!CGRAM_STAGE,x
    inc !TMP1 : inc !TMP1
    iny : iny : cpy.w #32 : beq + : jmp .stf_lp : +
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

; LoadTwistCard2: Swap bg2_twist2_map (Pal 0 / Pal 2 / Pal 3 staggered lines!) -> $5800 with all 3 palettes dark!
LoadTwistCard2:
    jsr WaitSwapIdle
    ; Start all 3 line palettes (Pal 0=+2, Pal 2=+66, Pal 3=+98) at alpha=0 so lines fade in cleanly one by one!
    ldx.w #2  : lda.w #0 : jsr SetTwistLineFade
    ldx.w #66 : lda.w #0 : jsr SetTwistLineFade
    ldx.w #98 : lda.w #0 : jsr SetTwistLineFade
    jsr ClearSwapBuf2KB
    sep #$20 : lda #!A_BG2_TWIST2_MAP_BANK : sta !TMP0
    rep #$30 : lda.w #!A_BG2_TWIST2_MAP_LEN : ldx.w #!A_BG2_TWIST2_MAP_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    jsr PreserveWinampInSwapBuf
    jsr ArmSwapToBg2Map
    rts

; DimTwistCard2AndUnleashMint: Dim ALL 3 Twist Card 2 palettes (Pal 0, 2, 3) to 70% silver + unleash Mint Bars!
DimTwistCard2AndUnleashMint:
    sep #$20 : lda #!A_BG2_TWIST_PAL_DIM_BANK : sta !TMP0
    rep #$30 : lda.w #30 : ldx.w #!A_BG2_TWIST_PAL_DIM_OFF+2 : ldy.w #!CGRAM_STAGE+2  : jsr CopyRomToWram
    sep #$20 : lda #!A_BG2_TWIST_PAL_DIM_BANK : sta !TMP0
    rep #$30 : lda.w #30 : ldx.w #!A_BG2_TWIST_PAL_DIM_OFF+2 : ldy.w #!CGRAM_STAGE+66 : jsr CopyRomToWram
    sep #$20 : lda #!A_BG2_TWIST_PAL_DIM_BANK : sta !TMP0
    rep #$30 : lda.w #30 : ldx.w #!A_BG2_TWIST_PAL_DIM_OFF+2 : ldy.w #!CGRAM_STAGE+98 : jsr CopyRomToWram
    lda #$0001 : sta !PAL_UPLOAD_REQ
    ; Unleash subtle 64-neuron Mint Writing Bars for the VERY FIRST TIME in the demo!
    sep #$20 : lda #!A_TWIST_MINT_RAMP_BANK : sta !TMP0
    rep #$30 : lda.w #128 : ldx.w #!A_TWIST_MINT_RAMP_OFF : ldy.w #!MINT_RAMP_WRAM : jsr CopyRomToWram
    ; Clear live MinGRU logit meter cleanly so Live Proof opens fresh on real W4 softmax spikes!
    ldx #$0000 : lda #$0000
.cl_mlv:
    sta.l $7E0000+!ML_VIS_BARS,x : inx : inx : cpx.w #32 : bne .cl_mlv
    lda #$0001 : sta !H_DIRTY
    rts

; LoadOhShitLsdPalettes: Load blazing chrome ohshit_pal -> CGRAM_STAGE+64 AND kaleido_pal -> LSD_PAL_WRAM!
LoadOhShitLsdPalettes:
    sep #$20 : lda #!A_OHSHIT_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_OHSHIT_PAL_OFF : ldy.w #!CGRAM_STAGE+64 : jsr CopyRomToWram
    sep #$20 : lda #!A_KALEIDO_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_KALEIDO_PAL_OFF : ldy.w #!LSD_PAL_WRAM : jsr CopyRomToWram
    lda #$0001 : sta !PAL_UPLOAD_REQ
    rts

LoadAct5FamilyAndLogo:
    jsr WaitSwapIdle
    ; Reset greets scroller cleanly to start of string!
    rep #$20 : lda #$0000 : sta.l $7E0000+!SCROLL_STATE+0 : sta.l $7E0000+!SCROLL_STATE+2
    sep #$20 : lda #!A_SKY_ACT5_BANK : sta !TMP0
    rep #$30 : lda.w #384 : ldx.w #!A_SKY_ACT5_OFF : ldy.w #!SKY_ACT_WRAM : jsr CopyRomToWram
    ; v8: Re-upload WRONG DECADE logo tiles ($7000) since Twist editorial cards shared $7000..$78FF during b19..25!
    sep #$20 : lda #!A_LOGO_TILES_BANK : sta !TMP0
    rep #$30 : lda.w #!A_LOGO_TILES_LEN : ldx.w #!A_LOGO_TILES_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    lda.w #!VRAM_SWAP_BUF : sta !SWAP_SRC : lda #$7000 : sta !SWAP_VRAM_DST
    lda.w #!A_LOGO_TILES_LEN : sta !SWAP_BYTES_REM : lda #$0001 : sta !SWAP_ACTIVE
    jsr WaitSwapIdle
    ; Restore golden-hour wireframe mountain ridge + WRONG DECADE logo on BG2 (+ snapshot !BG2_BASE_PAL)!
    sep #$20 : lda #!A_BG2_RIDGE_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #30 : ldx.w #!A_BG2_RIDGE_PAL_OFF+2 : ldy.w #!CGRAM_STAGE+2 : jsr CopyRomToWram
    sep #$20 : lda #!A_BG2_RIDGE_PAL_BANK : sta !TMP0
    rep #$30 : lda.w #32 : ldx.w #!A_BG2_RIDGE_PAL_OFF : ldy.w #!BG2_BASE_PAL : jsr CopyRomToWram
    jsr SetEqPalCopper
    sep #$20 : lda #!A_BG2_RIDGE_BANK : sta !TMP0
    rep #$30 : lda.w #!A_BG2_RIDGE_LEN : ldx.w #!A_BG2_RIDGE_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    lda.w #!VRAM_SWAP_BUF : sta !SWAP_SRC : lda #$7A00 : sta !SWAP_VRAM_DST
    lda.w #!A_BG2_RIDGE_LEN : sta !SWAP_BYTES_REM : lda #$0001 : sta !SWAP_ACTIVE
    jsr WaitSwapIdle
    sep #$20 : lda #!A_BG2_RIDGE_MAP_BANK : sta !TMP0
    rep #$30 : lda.w #4096 : ldx.w #!A_BG2_RIDGE_MAP_OFF : ldy.w #!VRAM_SWAP_BUF : jsr CopyRomToWram
    ; v10 Bugfix #3: Zero BG2 rows 19..21 (both 32x32 halves) so ZERO mountain tiles collide with Act V Winamp EQ!
    ldx #$0000 : lda #$0000
.clr_a5_eq:
    sta.l $7E0000+!VRAM_SWAP_BUF+1216,x ; screen 0 rows 19..21 (192 B)
    sta.l $7E0000+!VRAM_SWAP_BUF+3264,x ; screen 1 rows 19..21 (192 B)
    inx : inx : cpx.w #192 : bne .clr_a5_eq
    sep #$20 : lda #!A_LOGO_MAP_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_LOGO_MAP_OFF : ldy.w #!VRAM_SWAP_BUF+128 : jsr CopyRomToWram
    sep #$20 : lda #!A_LOGO_MAP_BANK : sta !TMP0
    rep #$30 : lda.w #320 : ldx.w #!A_LOGO_MAP_OFF : ldy.w #!VRAM_SWAP_BUF+2176 : jsr CopyRomToWram
    jsr RestoreLogoBg2Pal
    jsr ArmSwapToBg2Map
    rts

LoadEndoAnchors:
    rep #$20
    lda.w #!ANC_EYEL_X : sta.l $700000+!V_ANC0_X
    lda.w #!ANC_EYEL_Y : sta.l $700000+!V_ANC0_Y
    lda.w #!ANC_EYEL_Z : sta.l $700000+!V_ANC0_Z
    lda.w #!ANC_EYER_X : sta.l $700000+!V_ANC1_X
    lda.w #!ANC_EYER_Y : sta.l $700000+!V_ANC1_Y
    lda.w #!ANC_EYER_Z : sta.l $700000+!V_ANC1_Z
    rts

; Per-Act OBJ Pal 6 (CGRAM 224..239 -> !CGRAM_STAGE+448) for 8-Ch LED EQ + Labels + HUD!
SetEqPalCopper:
    rep #$30 : ldx #$0000
.ep0: lda.l EqPalCopperTbl,x : sta.l $7E0000+!CGRAM_STAGE+448,x : inx : inx : cpx.w #18 : bne .ep0
    lda #$0001 : sta !PAL_UPLOAD_REQ : rts
SetEqPalCyan:
    rep #$30 : ldx #$0000
.ep1: lda.l EqPalCyanTbl,x : sta.l $7E0000+!CGRAM_STAGE+448,x : inx : inx : cpx.w #18 : bne .ep1
    lda #$0001 : sta !PAL_UPLOAD_REQ : rts
SetEqPalCrimson:
    rep #$30 : ldx #$0000
.ep2: lda.l EqPalCrimsonTbl,x : sta.l $7E0000+!CGRAM_STAGE+448,x : inx : inx : cpx.w #18 : bne .ep2
    lda #$0001 : sta !PAL_UPLOAD_REQ : rts
SetEqPalPrism:
    rep #$30 : ldx #$0000
.ep3: lda.l EqPalPrismTbl,x : sta.l $7E0000+!CGRAM_STAGE+448,x : inx : inx : cpx.w #18 : bne .ep3
    lda #$0001 : sta !PAL_UPLOAD_REQ : rts

EqPalCopperTbl:  dw $0821, $08B1, $0D3A, $15DF, $229F, $435F, $67DF, $7FFF, $0821
EqPalCyanTbl:    dw $0821, $3882, $5924, $7208, $7AF0, $7F98, $7FFE, $7FFF, $0821
EqPalCrimsonTbl: dw $0821, $142C, $1836, $203F, $4F98, $73DC, $7FFE, $7FFF, $0821
EqPalPrismTbl:   dw $0821, $6848, $7E68, $3FE8, $1FF8, $36FF, $7DDF, $7FFF, $0821

ClearSwapBuf2KB:
    ; Zero FULL 4,096 B (both 32x32 screens of 64x32 BG2 map!) so flag-wave NEVER peeks at old BG2!
    rep #$30 : ldx #$0000 : lda #$0000
.csb: sta.l $7E0000+!VRAM_SWAP_BUF,x : inx : inx : cpx.w #4096 : bne .csb
    rts

ArmSwapToBg2Map:
    rep #$20
    lda.w #!VRAM_SWAP_BUF : sta !SWAP_SRC
    lda #$5800 : sta !SWAP_VRAM_DST
    lda.w #4096 : sta !SWAP_BYTES_REM
    lda #$0001 : sta !SWAP_ACTIVE
    rts

LoadTeapotAnchors:
    rep #$20
    lda.w #!ANC_SPOUT_X : sta.l $700000+!V_ANC0_X
    lda.w #!ANC_SPOUT_Y : sta.l $700000+!V_ANC0_Y
    lda.w #!ANC_SPOUT_Z : sta.l $700000+!V_ANC0_Z
    rts

LoadBunnyAnchors:
    rep #$20
    lda.w #!ANC_EARL_X : sta.l $700000+!V_ANC0_X
    lda.w #!ANC_EARL_Y : sta.l $700000+!V_ANC0_Y
    lda.w #!ANC_EARL_Z : sta.l $700000+!V_ANC0_Z
    lda.w #!ANC_EARR_X : sta.l $700000+!V_ANC1_X
    lda.w #!ANC_EARR_Y : sta.l $700000+!V_ANC1_Y
    lda.w #!ANC_EARR_Z : sta.l $700000+!V_ANC1_Z
    rts

; Clean Iconic Demoscene Chrome Years (#745): 1975 (Utah Teapot), 1994 (Stanford Bunny), 2029 (T-800)!
SetOdom1975:
SetOdom2023:
    sep #$20
    lda #1 : sta.l $7E0000+!ODOM_STATE+0
    lda #9 : sta.l $7E0000+!ODOM_STATE+1
    lda #7 : sta.l $7E0000+!ODOM_STATE+2
    lda #5 : sta.l $7E0000+!ODOM_STATE+3
    rep #$20 : rts

TriggerOdomRoll1994:
SetOdom1994:
SetOdom2024:
    sep #$20
    lda #1 : sta.l $7E0000+!ODOM_STATE+0
    lda #9 : sta.l $7E0000+!ODOM_STATE+1
    lda #9 : sta.l $7E0000+!ODOM_STATE+2
    lda #4 : sta.l $7E0000+!ODOM_STATE+3
    rep #$20 : rts

TriggerOdomRoll1996:
SetOdom2029:
    sep #$20
    lda #2 : sta.l $7E0000+!ODOM_STATE+0
    lda #0 : sta.l $7E0000+!ODOM_STATE+1
    lda #2 : sta.l $7E0000+!ODOM_STATE+2
    lda #9 : sta.l $7E0000+!ODOM_STATE+3
    rep #$20 : rts

; True 360-deg Radial Mint Spark Explosion (12 sparks from screen center -> 100% NMI-safe!)
SpawnRadialSparkBurst:
    rep #$30 : ldx #$0000 : ldy #$0000
.rsb:
    ; Angle idx = y * 21 (12 sparks spread evenly around 256-entry circle!)
    tya : asl a : asl a : asl a : asl a : clc : adc !TEL_VBLANKS : and #$00FF
    phx : tax
    lda.l $7E0000+!SIN256_WRAM,x : and #$00FF : xba : ora.w #22 ; vx_s8 | life=22!
    pha
    txa : clc : adc.w #64 : and #$00FF : tax
    lda.l $7E0000+!SIN256_WRAM,x : and #$00FF : bit #$0080 : beq .rsb_p : ora #$FF00
.rsb_p:
    asl a : asl a : sec : sbc.w #$0080
    sta !TMP0
    pla : plx
    sta.l $7E0000+!SPARKS_RAM+0,x
    lda.w #$8000 : sta.l $7E0000+!SPARKS_RAM+2,x
    lda.w #$7000 : sta.l $7E0000+!SPARKS_RAM+4,x
    lda !TMP0    : sta.l $7E0000+!SPARKS_RAM+6,x
    iny
    txa : clc : adc.w #8 : tax : cpx.w #96 : bne .rsb
    rts

; Act 0 Bar 1 Decrunch: crisp 4-spark diagonal cross-burst from (128, 112) on every 4th token!
SpawnDecrunchCrossBurst:
    rep #$30
    lda.w #$5014 : sta.l $7E0000+!SPARKS_RAM+0  : lda.w #$8000 : sta.l $7E0000+!SPARKS_RAM+2
    lda.w #$7000 : sta.l $7E0000+!SPARKS_RAM+4  : lda.w #$FE80 : sta.l $7E0000+!SPARKS_RAM+6
    lda.w #$B014 : sta.l $7E0000+!SPARKS_RAM+8  : lda.w #$8000 : sta.l $7E0000+!SPARKS_RAM+10
    lda.w #$7000 : sta.l $7E0000+!SPARKS_RAM+12 : lda.w #$FE80 : sta.l $7E0000+!SPARKS_RAM+14
    lda.w #$5014 : sta.l $7E0000+!SPARKS_RAM+16 : lda.w #$8000 : sta.l $7E0000+!SPARKS_RAM+18
    lda.w #$7000 : sta.l $7E0000+!SPARKS_RAM+20 : lda.w #$00E0 : sta.l $7E0000+!SPARKS_RAM+22
    lda.w #$B014 : sta.l $7E0000+!SPARKS_RAM+24 : lda.w #$8000 : sta.l $7E0000+!SPARKS_RAM+26
    lda.w #$7000 : sta.l $7E0000+!SPARKS_RAM+28 : lda.w #$00E0 : sta.l $7E0000+!SPARKS_RAM+30
    rts

; ---- Include Composer, Timeline, WRAM Engine & Static Small Data in Bank $00 ----
incsrc "composer.asm"
incsrc "timeline.asm"
incsrc "wram_engine.asm"
incsrc "wram_v5_vis.asm"

ZeroWord:
    dw $0000
FissionInflRom:
    incbin "../out/resolved/fission_infl_q88.bin"
ScrollerGlyphsData:
    incbin "../out/resolved/scroller_glyphs.bin"
CaptionTilesData:
    incbin "../out/resolved/caption_tiles.bin"

assert pc() <= $00FFB0, "Bank $00 code/data exceeded $00:FFB0 header!"

; ============================================================================
; Bank $01: SuperFX GSU-2 3DGS + VFX + MinGRU Engine ($01:8000..$01:FFFF)
; ============================================================================
incsrc "gsu_3dgs.asm"
incsrc "gsu_mingru.asm"

; ============================================================================
; Pad ROM to exact 512 KB (Banks $02..$0F patched linearly by rom/build.py!)
; ============================================================================
org $0FFFFF
    db $00
