; ============================================================================
; WRONG DECADE — WRAM-Resident 60 Hz Engine ($7E:0200..$7E:1BFF)
; ZERO Cart ROM or Cart SRAM reads inside this file (100% RON=1 safe!)
; ============================================================================
; Jump Table @ $7E:0200:
;   $0200: WramNmiHandler      (60 Hz VBlank NMI)
;   $0204: WramIrqHandler      (Line 208 V-IRQ Forced-Blank DMA)
;   $0208: WramBuildOam        (jsl $7E0208)
;   $020C: WramRunGsu          (jsl $7E020C)
;   $0210: WramSpcSendCmd      (jsl $7E0210: A8=cmd, $2141-$2143 already set!)
;   $0214: WramInitHdmaDefault (jsl $7E0214)
; ============================================================================

; Helper macro: stage HDMA channel c (1..7) descriptor into $7E:!HDMA_DESC+(c-1)*8
; Expects 8-bit A, 16-bit X/Y or rep #$20 handled explicitly.
macro stage_hdma(ch, dmap, bbad, tbl_addr)
    rep #$20
    lda.w #((<bbad><<8)|<dmap>) : sta.l $7E0000+!HDMA_DESC+((<ch>-1)*8)+0
    lda.w #<tbl_addr>           : sta.l $7E0000+!HDMA_DESC+((<ch>-1)*8)+2
    sep #$20
    lda.l $7E0000+!HDMA_BACK_BANK : sta.l $7E0000+!HDMA_DESC+((<ch>-1)*8)+4
endmacro

WramCodeSrc:
base $0200

WramNmiEntry:       jmp WramNmiHandler : nop    ; $0200
WramIrqEntry:       jmp WramIrqHandler : nop    ; $0204
WramBuildOamEntry:  jsr WramBuildOam : rtl      ; $0208
WramRunGsuEntry:    jsr WramRunGsu : rtl        ; $020C
WramSpcSendEntry:   jsr WramSpcSendCmd : rtl    ; $0210
WramInitHdmaEntry:  jsr WramBuildHdmaTables : rtl ; $0214

; ============================================================================
; Line 208 V-IRQ Handler: Stop HDMA, Enable Forced Blank, DMA 2,048 B VRAM!
; Finishes by ~scanline 221 (4 full scanlines before NMI @ 225 -> ZERO race!)
; ============================================================================
WramIrqHandler:
    rep #$30
    pha : phx : phy : phb : phd
    lda #$0000 : tcd
    sep #$20
    lda #$00 : pha : plb
    lda $4211                ; Acknowledge V-IRQ
    stz $420C                ; Stop HDMA immediately at line 208
    lda #$80 : sta $2100     ; Forced blank ON for lines 208..224!

    ; Save Ch 0 DMA registers ($4300..$4306) so MainLoop Ch 0 setup is 100% atomic!
    rep #$20
    lda $4300 : pha : lda $4302 : pha : lda $4305 : pha
    sep #$20 : lda $4304 : pha

    ; Mark IN_IRQ so NMI can NEVER touch DMA state if it ever overlapped!
    rep #$20
    lda #$0001 : sta !IRQ_FLAG

    ; Stream up to 1,536 B ($0600, ~9.3 lines -> finishes by line ~220, 5 lines before NMI!)
    lda !DMA_ACTIVE : beq .irq_done
    lda !DMA_TILES : beq .irq_done
    lda.w #$0600 : sta !NMI_T3
.irq_dma_lp:
    lda !DMA_C1 : beq .irq_fin_dma
    lda !NMI_T3 : sec : sbc !DMA_COL_B : sec : sbc #$0080 : bmi .irq_done
    sta !NMI_T3
    jsr WramDmaOneCol
    dec !DMA_C1 : bne .irq_dma_lp
.irq_fin_dma:
    stz !DMA_ACTIVE
    lda #$0001 : sta !FLIP_READY
.irq_done:
    stz !IRQ_FLAG
    ; Restore Ch 0 DMA registers ($4300..$4306)!
    sep #$20 : pla : sta $4304
    rep #$20 : pla : sta $4305 : pla : sta $4302 : pla : sta $4300
    rep #$30
    pld : plb : ply : plx : pla
    rti

; ============================================================================
; 60 Hz NMI Handler (Scanline 225 VBlank):
;   1. OAM (544 B) + CGRAM (320/512 B) + VRAM (3,584 B FB or Freeze-Beat Swap)
;      (Total worst-case DMA = 4,640 B = ~28.1 lines -> finishes by line ~253!)
;   2. Frame-on-the-Grid Display Flip (3/4/6 VBlank beat-locked presentation!)
;   3. PPU Register Sync + Atomic Staged HDMA Latch ($4310..$4374 -> $420C) + Exit Blank!
;   4. 60 Hz SPC700 Sync Poll + Trick B CGRAM Shader + Back-Buffer HDMA Builders + OAM
; ============================================================================
WramNmiHandler:
    rep #$30
    pha : phx : phy : phb : phd
    lda #$0000 : tcd
    sep #$20
    lda #$00 : pha : plb
    lda $4210                ; Acknowledge NMI
    stz $420C                ; Ensure HDMA off during VBlank DMA
    lda #$80 : sta $2100     ; Keep forced blank during VBlank DMA

    ; Save Ch 0 DMA registers ($4300..$4306) so NMI NEVER clobbers MainLoop Ch 0 setup!
    rep #$20
    lda $4300 : pha : lda $4302 : pha : lda $4305 : pha
    sep #$20 : lda $4304 : pha

    ; ---- 1a. DMA 544 B OAM Shadow Buffer -> OAM (Ch 0, ~3.3 lines) ----
    rep #$20
    stz $2102
    lda #$0400 : sta $4300
    lda.w #!OAM_BUF : sta $4302
    lda.w #544 : sta $4305
    sep #$20
    lda #$7E : sta $4304
    lda #$01 : sta $420B

    ; ---- 1b. DMA CGRAM (Full 512 B on act swap OR 320 B Trick B BG1 32..191) ----
    lda !PAL_UPLOAD_REQ : beq .chk_bg1_pal
    stz !PAL_UPLOAD_REQ
    stz !BG1_PAL_REQ         ; Cancel any stale shader upload so act palette / white bookend NEVER gets overwritten!
    stz $2121
    rep #$20
    lda #$2200 : sta $4300
    lda.w #!CGRAM_STAGE : sta $4302
    lda.w #512 : sta $4305
    sep #$20
    lda #$7E : sta $4304
    lda #$01 : sta $420B
    bra .pal_done
.chk_bg1_pal:
    lda !BG1_PAL_REQ : beq .chk_bg2_pal
    stz !BG1_PAL_REQ
    lda #32 : sta $2121
    rep #$20
    lda #$2200 : sta $4300
    lda.w #!CGRAM_BG1_SHADED : sta $4302
    lda.w #320 : sta $4305
    sep #$20
    lda #$7E : sta $4304
    lda #$01 : sta $420B
.chk_bg2_pal:
    ; v12.9: 0.2-line DMA of BG2 Pal 0 (CGRAM 1..15) for 60 Hz Pouet Wireframe Mountains & Vaporwave City!
    lda.l $7E0000+!BG2_PAL_REQ : beq .pal_done
    lda #$00 : sta.l $7E0000+!BG2_PAL_REQ
    lda #1 : sta $2121
    rep #$20
    lda #$2200 : sta $4300
    lda.w #!CGRAM_STAGE+2 : sta $4302
    lda.w #30 : sta $4305
    sep #$20
    lda #$7E : sta $4304
    lda #$01 : sta $420B
.pal_done:

    ; ---- 1d. v5 Winamp 32-Band Spectrum Map (192 B) + 96x16 Connected-Pixel Oscilloscope (768 B) DMA ----
    rep #$20
    lda !IRQ_FLAG : ora !SWAP_ACTIVE : bne .v5_dma_done
    lda !EQ_MAP_DMA_REQ : beq .chk_sc_dma
    stz !EQ_MAP_DMA_REQ
    sep #$20 : lda #$80 : sta $2115
    rep #$20
    lda !WINAMP_VRAM_DST : sta $2116
    lda #$1801 : sta $4300
    lda.w #!WINAMP_MAP : sta $4302
    lda.w #192 : sta $4305
    sep #$20 : lda #$7E : sta $4304 : lda #$01 : sta $420B
    rep #$20
.chk_sc_dma:
    lda !SCOPE_DMA_REQ : beq .v5_dma_done
    stz !SCOPE_DMA_REQ
    sep #$20 : lda #$80 : sta $2115
    rep #$20
    lda #$7E80 : sta $2116
    lda #$1801 : sta $4300
    lda.w #!OSC_TILES : sta $4302
    lda.w #704 : sta $4305   ; 22 tiles (11x2 = 88x16 px) -> $7E80..$7FDF (leaves $7FE0..$7FFF 100% ZEROED!)
    sep #$20 : lda #$7E : sta $4304 : lda #$01 : sta $420B
.v5_dma_done:

    ; ---- 1c. VRAM DMA: Prioritize rare BG2/OBJ Swap FIRST (1-2 VBl), else FB cols (<=3,584 B)! ----
    rep #$20
    lda !IRQ_FLAG : beq .vram_ok
    jmp .vram_dma_done       ; Never touch Ch 0 or VRAM if V-IRQ was preempted!
.vram_ok:
    lda !SWAP_ACTIVE : beq .chk_fb_dma
    lda !SWAP_BYTES_REM : beq .sw_done
    cmp.w #$0C00 : bcc .sw_chunk
    lda.w #$0C00
.sw_chunk:
    sta !NMI_T0
    sep #$20 : lda #$80 : sta $2115
    rep #$20
    lda !SWAP_VRAM_DST : sta $2116
    lda #$1801 : sta $4300
    lda !SWAP_SRC : sta $4302
    lda !NMI_T0 : sta $4305
    sep #$20 : lda #$7E : sta $4304 : lda #$01 : sta $420B
    rep #$20
    lda !SWAP_SRC : clc : adc !NMI_T0 : sta !SWAP_SRC
    lda !NMI_T0 : lsr a : clc : adc !SWAP_VRAM_DST : sta !SWAP_VRAM_DST
    lda !SWAP_BYTES_REM : sec : sbc !NMI_T0 : sta !SWAP_BYTES_REM
    bne .vram_dma_done
.sw_done:
    stz !SWAP_ACTIVE
    bra .vram_dma_done

.chk_fb_dma:
    lda !DMA_ACTIVE : beq .vram_dma_done
    lda !DMA_TILES : beq .nmi_fin_dma
    lda.w #$0B00 : sta !NMI_T3
.nmi_fb_lp:
    lda !DMA_C1 : beq .nmi_fin_dma
    lda !NMI_T3 : sec : sbc !DMA_COL_B : sec : sbc #$0080 : bmi .vram_dma_done
    sta !NMI_T3
    jsr WramDmaOneCol
    dec !DMA_C1 : bne .nmi_fb_lp
.nmi_fin_dma:
    stz !DMA_ACTIVE
    lda #$0001 : sta !FLIP_READY
.vram_dma_done:

    ; ---- 2. Zero-Stall Tear-Free Presentation Flip (clears HIDE_BG1_FLIP on exact VBlank new scene arrives!) ----
    rep #$20
    lda !FLIP_READY : bne + : jmp .no_flip : +
.do_flip:
    stz !FLIP_READY
    ; v12.7: GSU-Flip-Synchronized Palette Commit — 1.9-line DMA ONLY inside VBlank (ZERO CPU copy overrun!)
    lda !DEFER_PAL_FLIP : beq .dp_done
    dec a : sta !DEFER_PAL_FLIP
    bne .dp_done
    sep #$20
    lda #32 : sta $2121
    rep #$20
    lda #$2200 : sta $4300
    lda.w #!DEFER_PAL_BUF : sta $4302
    lda.w #320 : sta $4305
    sep #$20
    lda #$7E : sta $4304
    lda #$01 : sta $420B
    rep #$20
    lda #$0001 : sta !DEFER_PAL_SYNC ; Defer 320 B WRAM mirror copy until AFTER $2100 exits forced blank!
.dp_done:
    ; v12.3: Decrement HIDE_BG1_FLIP counter (2 skips stale in-flight flip + reveals cleanly on new scene's first flip!)
    lda !HIDE_BG1_FLIP : beq .hf_ok
    dec a : sta !HIDE_BG1_FLIP
.hf_ok:
    sep #$20
    lda !PEND_BUF_IDX : bne .show_b
    lda #$70 : bra .set_nba ; BG1=$0000 (FB A), BG2=$7000
.show_b:
    lda #$73                ; BG1=$3000 (FB B), BG2=$7000
.set_nba:
    sta $210B
    ; Trick C: Single BG1SC switch (Window=$28 vs Kaleidoscope=$2C)!
    lda !WANT_KALEIDO : beq .sc_win
    lda #$2C : sta $2107
    rep #$20 : lda #$0001 : sta !TEL_KALEIDO : bra .flip_cnt
.sc_win:
    lda #$28 : sta $2107
    rep #$20 : stz !TEL_KALEIDO
.flip_cnt:
    inc !TEL_FRAMES
.no_flip:

    ; ---- 3. PPU Scroll, Mosaic, Color Math, & Window Sync ----
    sep #$20
    ; BG1HOFS / BG1VOFS (default VOFS=-1 so row r = y*8!)
    rep #$20
    lda #$0000 : sec : sbc !BG1_SCR_X
    sep #$20 : sta $210D : xba : sta $210D
    rep #$20
    lda #$FFFF : sec : sbc !BG1_SCR_Y
    ; v3 Global 60 Hz Kick Micro-Punch (+2 px BG1VOFS on heavy kicks; OFF during intro b1..6 & lasers!)
    ldx !BEAT_VBL : cpx.w #2 : bcs .vofs_np
    ldx !CRT_PHASE : bne .vofs_np
    ldx !FROZEN_BG1 : bne .vofs_np
    ldx !LASER_EN : bne .vofs_np
    ldx !SPC_BAR : cpx.w #7 : bcc .vofs_np
    clc : adc.w #2
.vofs_np:
    sep #$20 : sta $210E : xba : sta $210E
    ; BG2HOFS / BG2VOFS (default HOFS=0, VOFS=-1 + BG2_SCR_Y; HDMA Ch 3/4 drives all scrolling & split-screen locks!)
    sep #$20
    stz $210F : stz $210F
    rep #$20
    lda #$FFFF : clc : adc !BG2_SCR_Y
    sep #$20 : sta $2110 : xba : sta $2110
.bg2_scr_done:

    ; Main screen layer enable ($212C): MASTER_BRIGHT==0 -> $00 (kills ALL 1-frame ghost flashes!), BG2_MODE=6 -> $12!
    lda !MASTER_BRIGHT : beq .hide_all
    lda !BG2_MODE : cmp #$06 : beq .bg2_only
    cmp #$00 : bne .bg2_en
    lda !VIS_MODE : and #$07 : beq .no_bg2_en
.bg2_en:
    lda #$13 : bra .set_tm ; BG1 + BG2 + OBJ
.bg2_only:
    lda #$12 : bra .set_tm ; Twist Cards / v10 2D Teapot: BG2 + OBJ only (hides BG1 completely!)
.hide_all:
    lda #$00 : bra .set_tm ; Pitch-black blackout: disable ALL layers at line 0 (zero 1-frame ghost!)
.no_bg2_en:
    lda !FROZEN_BG1 : bne .obj_only
    lda #$11 : bra .set_tm ; BG1 + OBJ only
.obj_only:
    lda #$10               ; OBJ only (pure CRT Power-On / Power-Off beam & phosphor star-spark!)
.set_tm:
    ; v12.1: Mask out BG1 (bit 0) while awaiting new scene's first rendered frame (ZERO stray transition lump!)
    ldx !HIDE_BG1_FLIP : beq .tm_wr
    and #$FE
.tm_wr:
    sta $212C

    ; Mosaic ($2106): BG1 mosaic
    lda !MOSAIC_LVL : asl a : asl a : asl a : asl a : ora #$01 : sta $2106

    ; Color Math ($2130/$2131/$2132): Drop White Flash vs MRI Laser vs Bunny Shadow!
    ; v12: FLASH_LEVEL >= 26 (b7.0 colossal drop) flashes full screen ($3F); softer flashes (<26)
    ;      flash ONLY BG1 ($21) so black space & bottom Winamp EQ NEVER wash out to flat mid-gray!
    lda !FLASH_LEVEL : beq .cm_no_flash
    ora #$E0 : sta $2132   ; R+G+B = FLASH_LEVEL
    lda #$00 : sta $2130   ; Math w/ fixed color
    lda !FLASH_LEVEL : cmp #26 : bcs .fl_full
    lda #$01 : bra .fl_sub ; BG1-only crisp specular flash ($01 = BG1 ONLY, ZERO sky/backdrop/Winamp washout!)
.fl_full:
    lda #$3F               ; Full-screen white impact on colossal drop!
.fl_sub:
    sta $2131
    lda !FLASH_LEVEL : sec : sbc #5 : bpl .fl_ok : lda #$00
.fl_ok:
    sta !FLASH_LEVEL
    bra .cm_done
.cm_no_flash:
    lda !LASER_EN : beq .cm_no_laser
    lda #$00 : sta $2130   ; MRI Laser uses HDMA Ch 6 (COLDATA) + Ch 7 (CGADSUB)!
    lda #$00 : sta $2131
    bra .cm_done
.cm_no_laser:
    lda !SHADOW_EN : beq .cm_off
    ; Act II: Subscreen = BG2 (neon grid); HDMA Ch 7 enables HALF-ADD ($50) ONLY on shadow lines y=158..173!
    lda #$02 : sta $212D
    lda #$02 : sta $2130   ; Enable subscreen color math
    lda #$00 : sta $2131   ; Default OFF (Ch 7 turns on $50 for shadow band only!)
    bra .cm_done
.cm_off:
    stz $212D
    lda #$00 : sta $2130 : sta $2131 : lda #$E0 : sta $2132
.cm_done:

    ; CRT Power-On / Power-Off Horizontal Beam Window (CRT_PHASE >= 97):
    ; Color Window 1 ($2125=$20) + Force Main Screen Black OUTSIDE Color Window ($2130=$70)
    ; clips ALL layers + Backdrop CGRAM 0 ($7FFF white) to pure #000000 outside [WH0..255-WH0]!
    rep #$20
    lda !CRT_PHASE : cmp.w #97 : bcc .win_off
    sec : sbc.w #97 : asl a ; 0..126 -> shrink/expand horizontal beam [w .. 255-w]
    cmp.w #127 : bcc .wh_ok : lda.w #127
.wh_ok:
    sep #$20
    sta $2126              ; WH0 = left edge
    eor #$FF : sta $2127   ; WH1 = 255 - left edge
    stz $2123 : stz $212E
    lda #$20 : sta $2125   ; Color Window 1 enabled (normal: inside [WH0..WH1])
    lda #$70 : sta $2130   ; Clip Main Screen to #000000 OUTSIDE Color Window + math off!
    bra .win_done
.win_off:
    sep #$20
    stz $2123 : stz $2125 : stz $212E
.win_done:

    ; ---- 4. Atomically Latch Staged HDMA Descriptors ($4310..$4374) & Arm $420C BEFORE Line 0! ----
    rep #$30
    ldx #$0000               ; index into $7E:!HDMA_DESC (0, 8, ..., 48)
    ldy #$0010               ; offset from $4300 ($4310, $4320, ..., $4370)
.hd_apply:
    lda.l $7E0000+!HDMA_DESC+0,x : sta $4300,y ; DMAPx + BBADx
    lda.l $7E0000+!HDMA_DESC+2,x : sta $4302,y ; A1TxL + A1TxH
    sep #$20
    lda.l $7E0000+!HDMA_DESC+4,x : sta $4304,y ; A1Bx ($7E or $7F Front Buffer!)
    rep #$20
    txa : clc : adc.w #8 : tax
    tya : clc : adc.w #16 : tay
    cpx.w #56 : bne .hd_apply

    sep #$20
    lda !MASTER_BRIGHT : beq .nmi_blk
    lda !HDMA_MASK : sta $420C
    stz $2100              ; Exit forced blank (brightness 0 -> HDMA Ch 1 drives 0..15=$00, 16..207=BRIGHT!)
    bra .nmi_unblk
.nmi_blk:
    stz $420C              ; Pitch-black blackout: kill HDMA & hold forced-blank ($80) on Frame 0 (ZERO ghost!)
    lda #$80 : sta $2100
.nmi_unblk:

    ; ---- 5. Advance Counters & Double-Read SPC700 Ports ($2140..$2143) ----
    rep #$20
    inc !TEL_VBLANKS
    lda #$0001 : sta !NMI_FLAG
    inc !VBL_SUB : lda !VBL_SUB : cmp.w #6 : bcc .vs_ok : stz !VBL_SUB
.vs_ok:
    inc !BEAT_VBL : lda !BEAT_VBL : cmp.w #24 : bcc .bv_ok : stz !BEAT_VBL
.bv_ok:
    jsr WramPollSpcSync

    ; v12.7: Mirror committed !DEFER_PAL_BUF -> !CGRAM_STAGE+64 safely AFTER $2100 exited forced blank!
    rep #$30
    lda !DEFER_PAL_SYNC : beq .dp_sync_done
    stz !DEFER_PAL_SYNC
    ldx #$0000
.dp_sync_lp:
    lda.l $7E0000+!DEFER_PAL_BUF,x : sta.l $7E0000+!CGRAM_STAGE+64,x
    inx : inx : cpx.w #320 : bne .dp_sync_lp
.dp_sync_done:

    ; ---- 6. 30 Hz Trick B CGRAM Deferred Shader (1=Chrome/Gold, 2=Prismatic, 3=T-800 Eyes, 4=LSD Crossfade!) ----
    ; Runs on even VBlanks (30 Hz) -> cuts NMI CPU cost 50% with zero visual loss on 15 FPS geometry!
    rep #$20
    lda !TEL_VBLANKS : and #$0001 : bne .no_shader
    lda !SHADER_EN : beq .no_shader
    cmp.w #2 : beq .do_prism
    cmp.w #3 : beq .do_endo
    cmp.w #4 : beq .do_lsd_xf
    cmp.w #5 : beq .do_flat_ch
    cmp.w #6 : beq .do_molten_ch
    jsr WramUpdateCgramShader : bra .no_shader
.do_prism:
    jsr WramCyclePrismaticPal : bra .no_shader
.do_endo:
    jsr WramUpdateEndoChromeShader : bra .no_shader
.do_lsd_xf:
    jsl $7EA01C              ; V5UpdateLsdCrossfadePal (smooth Chrome -> cycling Acid Rainbow!)
    bra .no_shader
.do_flat_ch:
    jsr WramUpdateCgramShader
    jsl $7EA020              ; V5BlendFlatToChrome (smooth Flat 2D Matte -> live 60 Hz Chrome!)
    bra .no_shader
.do_molten_ch:
    jsl $7EA024              ; V5BlendMoltenToChrome (v12.4 ultra-fast ~18-line Molten -> T2 Mirror Chrome!)
.no_shader:

    ; ---- 7. Ultra-Lean Balanced NMI Schedule (<= 100 scanlines/frame -> ZERO stalls, 12.5-55 FPS!):
    ;   EVEN VBlanks: CGRAM Shader (30 Hz) + V5UpdateSpectrum (30 Hz) + WramBuildOam (30 Hz!)
    ;   ODD  VBlanks: WramBuildHdmaTables (30 Hz) + V5RenderScope (30 Hz) [+ WramBuildOam @ 60 Hz ONLY for Act V scroller!]
    ;   NOTE: When H_DIRTY / CRT_PHASE / LASER_EN forces HDMA on an EVEN VBlank, STILL run V5UpdateSpectrum + WramBuildOam
    ;         so Freeze-Beat b11 Live Piano Roll updates at 30 Hz AND Bar 37 CRT-off clears Act V greets on frame 1!
    rep #$20
    lda !COMP_WIN : beq .do_oam_hdma
    cmp.w #2 : beq .do_oam_hdma
    lda !H_DIRTY : ora !CRT_PHASE : bne .do_oam_hdma
    lda !TEL_VBLANKS : and #$0001 : bne .skip_hdma_oam
.do_oam_hdma:
    lda !H_DIRTY : ora !CRT_PHASE : ora !LASER_EN : bne .run_hdma
    lda !TEL_VBLANKS : and #$0001 : beq .run_even_vis
.run_hdma:
    stz !H_DIRTY
    jsr WramBuildHdmaTables
    rep #$20
    lda !TEL_VBLANKS : and #$0001 : beq .run_even_vis ; EVEN VBlank: also update Winamp + OAM (b11 Piano Roll & b37 clear!)
    jsl $7EA004              ; ODD VBlank: V5RenderScope connected-pixel oscilloscope (30 Hz)!
    rep #$20
    lda !SCROLL_EN : beq .skip_hdma_oam               ; Keep Act V scroller silky 60 Hz!
    jsr WramBuildOam
    bra .skip_hdma_oam
.run_even_vis:
    jsl $7EA000              ; V5UpdateSpectrum: 32-band pitch-tracked Winamp spectrum (30 Hz)!
    jsl $7EA028              ; V5UpdateBg2PouetPal: 30 Hz Pouet wireframe pulse + vaporwave city twinkle!
    jsr WramBuildOam         ; OAM + Live Piano Roll (30 Hz!)
.skip_hdma_oam:

    ; ---- 9. Read SNES Joypad 1 ($4218) ----
    sep #$20
.wait_joy:
    lda $4212 : and #$01 : bne .wait_joy
    rep #$20
    lda $4218 : sta !JOY_CUR
    lda !JOY_PREV : eor #$FFFF : and !JOY_CUR : ora !JOY_NEW : sta !JOY_NEW
    lda !JOY_CUR : sta !JOY_PREV

    ; Restore Ch 0 DMA registers ($4300..$4306)!
    sep #$20 : pla : sta $4304
    rep #$20 : pla : sta $4305 : pla : sta $4302 : pla : sta $4300
    rep #$30
    pld : plb : ply : plx : pla
    rti

; ============================================================================
; WramPollSpcSync: Double-read $2140..$2143 (exact spc/SPC_ABI.md §3.1!)
; Detects kicks (snaps Trick B light azimuth), snares (specular flash), & lead notes (mint sparks!)
; ============================================================================
WramPollSpcSync:
    sep #$20
.reread:
    lda $2140 : sta !NMI_T0
    lda $2141 : sta !NMI_T0+1
    lda $2142 : sta !NMI_T1
    lda $2143 : sta !NMI_T1+1
    lda $2140 : cmp !NMI_T0   : bne .reread
    lda $2141 : cmp !NMI_T0+1 : bne .reread
    lda $2142 : cmp !NMI_T1   : bne .reread
    lda $2143 : cmp !NMI_T1+1 : bne .reread

    ; Unpack row = $2140 & $0F, bar = $2141
    lda !NMI_T0 : and #$0F : sta !SPC_ROW : stz !SPC_ROW+1
    lda !NMI_T0+1 : sta !SPC_BAR : stz !SPC_BAR+1
    rep #$20
    lda !SPC_ROW : sta !TEL_ROW
    lda !SPC_BAR : sta !TEL_BAR
    ; Instant un-dim on Bar 7 downbeat (v9: after Bar 6.15 stillness breath before WRONG DECADE Drop!)
    cmp.w #7 : bne .not_b3_br
    lda.w #15 : sta !MASTER_BRIGHT
.not_b3_br:

    ; Detect new row -> reset VBL_SUB & tick BEAT_VBL!
    lda !SPC_ROW : cmp !SPC_PREV_ROW : beq .same_row
    sta !SPC_PREV_ROW
    stz !VBL_SUB
    inc !ROW_TOTAL
    and #$0003 : bne .same_row
    stz !BEAT_VBL
.same_row:

    ; Unpack 3-Phase 60 Hz Real Hardware S-DSP Telemetry (exact spc/SPC_ABI.md v1.2 §3.1!)
    ;   P2 bit 7 == 0: SYNC packet (snare_hit[6], kick_envx[5..0]<<1, lead_seq[7..6], lead_pitch[5..0])
    ;   P2 bit 7 == 1: VIZ packet (bit6=0 -> V0..V3 Lead/Echo/Arp/Bass; bit6=1 -> V4..V7 Kick/Snare/Hats/FX!)
    sep #$20
    lda !NMI_T1
    bmi .viz_pkt
    ; SYNC packet:
    and #$3F : asl a : sta !SPC_KICK_ENVX : stz !SPC_KICK_ENVX+1
    lda !NMI_T1 : asl a : rol a : and #$01 : sta !SPC_SNARE_HIT : stz !SPC_SNARE_HIT+1
    lda !NMI_T1+1 : and #$3F : sta !SPC_LEAD_PITCH : stz !SPC_LEAD_PITCH+1
    lda !NMI_T1+1 : rol a : rol a : rol a : and #$03 : sta !SPC_LEAD_SEQ : stz !SPC_LEAD_SEQ+1
    bra .sync_edges
.viz_pkt:
    ; VIZ packet: scale 3-bit hardware VxENVX (0..7) -> 0..15 (0->0, 1..7->val*2+1) into !EQ_RAW[0..7]!
    ldx #$0000 : bit #$40 : beq .vb_ok : ldx #$0004
.vb_ok:
    lda !NMI_T1 : lsr a : lsr a : lsr a : and #$07 : beq .v0z : asl a : inc a
.v0z: sta.l $7E0000+!EQ_RAW+0,x
    lda !NMI_T1 : and #$07 : beq .v1z : asl a : inc a
.v1z: sta.l $7E0000+!EQ_RAW+1,x
    lda !NMI_T1+1 : lsr a : lsr a : lsr a : and #$07 : beq .v2z : asl a : inc a
.v2z: sta.l $7E0000+!EQ_RAW+2,x
    lda !NMI_T1+1 : and #$07 : beq .v3z : asl a : inc a
.v3z: sta.l $7E0000+!EQ_RAW+3,x
    rep #$20
    rts

.sync_edges:
    rep #$20
    ; Kick attack edge (kick_envx jumped >= +24 above prev) -> snap Trick B azimuth + sky boost!
    lda !SPC_KICK_ENVX : sec : sbc !SPC_PREV_KICK
    cmp.w #24 : bmi .no_kick_atk
    lda !SHADER_AZ : clc : adc.w #5 : and #$001F : sta !SHADER_AZ
    lda.w #4 : sta !SKY_KICK_BOOST
.no_kick_atk:
    lda !SPC_KICK_ENVX : sta !SPC_PREV_KICK
    lda !SKY_KICK_BOOST : beq .no_sb : dec !SKY_KICK_BOOST
.no_sb:

    ; Snare attack edge -> 3-frame white specular glint!
    lda !SPC_SNARE_HIT : beq .sn_off
    lda !SPC_PREV_SNARE : bne .sn_done
    lda.w #3 : sta !SHADER_SPEC
    bra .sn_done
.sn_off:
    lda !SHADER_SPEC : beq .sn_done : dec !SHADER_SPEC
.sn_done:
    lda !SPC_SNARE_HIT : sta !SPC_PREV_SNARE

    ; Lead note-on edge (lead_seq changed & pitch > 0) -> spawn lively 4-spark mint fountain (SPARK_MODE 1..3 ONLY!)
    ; v12.9 Fix #3: Never fire anchor bursts during SPARK_MODE=4 (Molten Embers) or 5 (Cryo Sparks) -> ZERO stray top-left dot!
    lda !SPARK_MODE : beq .no_lspark
    cmp.w #4 : bcs .no_lspark
    lda !SPC_LEAD_SEQ : cmp !SPC_PREV_LSEQ : beq .chk_amb_spark
    sta !SPC_PREV_LSEQ
    lda !SPC_LEAD_PITCH : beq .no_lspark
    jsr WramSpawnLeadBurst
    bra .no_lspark
.chk_amb_spark:
    ; Gentle continuous ambient mint spark every 12 VBlanks while spout/ears active!
    lda !SPARK_MODE : cmp.w #3 : bcs .no_lspark
    lda !TEL_VBLANKS : and #$000F : bne .no_lspark
    jsr WramSpawnLeadSpark
.no_lspark:
    rts

; ============================================================================
; WramUpdateCgramShader: Trick B 60 Hz CGRAM Deferred Shader (CGRAM 32..191!)
; Computes 10 albedos x 16 normal bins = 160 BGR555 colors in ~2,800 cycles!
; ============================================================================
WramUpdateCgramShader:
    phb
    sep #$20 : lda #$7E : pha : plb ; DBR = $7E for fast WRAM table reads/writes!
    rep #$30
    lda !SHADER_AZ : and #$001F
    asl a : asl a : asl a : asl a : sta !NMI_T0       ; az * 16 (byte offset into SHADE_LUT)
    asl a : sta !NMI_T1                               ; az * 32 (byte offset into ENV_CHROME/GOLD!)

    ldy #$0000               ; output byte offset in !CGRAM_BG1_SHADED (0..318)
    stz !NMI_T2              ; albedo index a = 0..9
.sh_alb:
    ldx !NMI_T2
    lda.w !ALBEDO_KIND_WRAM,x : and #$00FF
    cmp.w #2 : beq .sh_chrome
    cmp.w #3 : beq .sh_gold
    cmp.w #1 : beq .sh_ramp
.sh_chrome:
    ldx !NMI_T1
    lda.w #16 : sta !NMI_T3
.sh_ch_lp:
    lda.w !ENV_CHROME_WRAM,x : sta.w !CGRAM_BG1_SHADED,y
    inx : inx : iny : iny : dec !NMI_T3 : bne .sh_ch_lp
    bra .sh_next_alb

.sh_gold:
    ldx !NMI_T1
    lda.w #16 : sta !NMI_T3
.sh_gd_lp:
    lda.w !ENV_GOLD_WRAM,x : sta.w !CGRAM_BG1_SHADED,y
    inx : inx : iny : iny : dec !NMI_T3 : bne .sh_gd_lp
    bra .sh_next_alb

.sh_ramp:
    lda !NMI_T2 : asl a : asl a : asl a : asl a : asl a : asl a
    clc : adc.w #!RAMPS_WRAM : sta !NMI_T3 ; ramp base ptr
    ldx !NMI_T0              ; index into SHADE_LUT_WRAM[az*16 + b]
    lda.w #16 : pha
.sh_rm_lp:
    lda.w !SHADE_LUT_WRAM,x : and #$001F : asl a
    clc : adc !NMI_T3 : phx : tax
    lda.w $0000,x : sta.w !CGRAM_BG1_SHADED,y
    plx : inx : iny : iny
    pla : dec a : beq .sh_next_alb : pha : bra .sh_rm_lp

.sh_next_alb:
    inc !NMI_T2 : lda !NMI_T2 : cmp.w #10 : bcc .sh_alb

    ; v3 Dual-Light 60 Hz Chrome Shader: Electric-Cyan Rim Glint on opposite azimuth (SHADER_AZ + 16)!
    lda !SHADER_AZ : clc : adc.w #16 : and #$001F : asl a : tax
    lda.w !SPEC_BINS_WRAM,x : and #$000F : asl a : tay
    lda #$7FEB               ; Electric cyan rim reflection (#58F8FF -> B=31, G=31, R=11)!
    sta.w !CGRAM_BG1_SHADED+0,y

    ; Snare Specular Flash: write $7FFF to the 2 peak spec bins across albedos 0..3!
    lda !SHADER_SPEC : beq .sh_done
    lda !SHADER_AZ : and #$001F : asl a : tax
    lda.w !SPEC_BINS_WRAM,x : and #$000F : asl a : tay
    lda #$7FFF
    sta.w !CGRAM_BG1_SHADED+0,y  : sta.w !CGRAM_BG1_SHADED+32,y
    sta.w !CGRAM_BG1_SHADED+64,y : sta.w !CGRAM_BG1_SHADED+96,y
    lda.w !SPEC_BINS_WRAM+1,x : and #$000F : asl a : tay
    lda #$7FFF
    sta.w !CGRAM_BG1_SHADED+0,y  : sta.w !CGRAM_BG1_SHADED+32,y
    sta.w !CGRAM_BG1_SHADED+64,y : sta.w !CGRAM_BG1_SHADED+96,y
.sh_done:
    lda #$0001 : sta !BG1_PAL_REQ
    plb
    rts

; ============================================================================
; WramCyclePrismaticPal: 60 Hz Prismatic CGRAM Cycling for Shatter & Kaleidoscope!
; Rotates 160-color prismatic palette (!CGRAM_STAGE+64..383) by +2 entries every 2 frames!
; ============================================================================
WramCyclePrismaticPal:
    rep #$20
    lda !TEL_VBLANKS : and #$0001 : bne .pr_ret
    phb
    sep #$20 : lda #$7E : pha : plb
    rep #$30
    ; Phase offset in bytes = ((TEL_VBLANKS >> 1) * 4) % 320 (2 color steps every 2 frames!)
    lda !TEL_VBLANKS : and #$007E : asl a ; 0, 4, 8, ..., 252
    tax                      ; src offset in 0..318
    ldy #$0000               ; dst offset in !CGRAM_BG1_SHADED (0..318)
.pr_lp:
    lda.w !CGRAM_STAGE+64,x
    sta.w !CGRAM_BG1_SHADED,y
    inx : inx : cpx.w #320 : bcc .pr_wx : ldx #$0000
.pr_wx:
    iny : iny : cpy.w #320 : bne .pr_lp
    lda #$0001 : sta !BG1_PAL_REQ
    plb
.pr_ret:
    rts

; ============================================================================
; WramUpdateEndoChromeShader: 60 Hz Liquid Titanium Mirror Chrome + Pulsing Red Eyes!
; Drives CGRAM 32..47 (liquid silver mirror), 48..63 (dark gunmetal socket),
; & pulses CGRAM 184..191 blazing Terminator crimson-to-white-hot at 60 Hz!
; ============================================================================
WramUpdateEndoChromeShader:
    phb
    sep #$20 : lda #$7E : pha : plb
    rep #$30
    ; Copy base endo_pal from !CGRAM_STAGE+64..383 -> !CGRAM_BG1_SHADED so non-GBuf morph/slice stays intact!
    ldx #$0000
.ec_cp:
    lda.w !CGRAM_STAGE+64,x : sta.w !CGRAM_BG1_SHADED,x
    inx : inx : cpx.w #320 : bne .ec_cp

    ; Mirror Chrome G-Buffer sweep (CGRAM 32..63) ONLY when ACT_FLAGS bit 4 ($10) Mirror-Chrome mode is active!
    lda !ACT_FLAGS : and #$0010 : beq .ec_eyes
    lda !CAM_YAW : lsr a : lsr a : lsr a : clc : adc !SHADER_AZ : and #$000F : sta !NMI_T0
    ; Fill CGRAM 32..47 (blinding liquid titanium silver) & 48..63 (dark gunmetal crevice chrome)!
    ldy #$0000
.ec_lp:
    tya : lsr a : clc : adc !NMI_T0 : and #$000F : asl a : tax
    lda.w EndoChromeMirrorLut,x
    ; On snare strobe flash top speculars pure white!
    ldx !SHADER_SPEC : beq .ec_w0
    cmp.w #$4A52 : bcc .ec_w0
    lda #$7FFF
.ec_w0:
    sta.w !CGRAM_BG1_SHADED,y        ; CGRAM 32..47 (Mirror Titanium Chrome!)
    tya : lsr a : clc : adc !NMI_T0 : and #$000F : asl a : tax
    lda.w EndoChromeDarkLut,x
    sta.w !CGRAM_BG1_SHADED+32,y     ; CGRAM 48..63 (Dark Gunmetal Crevice Chrome!)
    iny : iny : cpy.w #32 : bne .ec_lp

    ; Crimson laser rim glint onto chrome bin 15 when MRI Laser active!
    lda !LASER_EN : beq .ec_eyes
    lda #$187F : sta.w !CGRAM_BG1_SHADED+28
    lda #$2D9F : sta.w !CGRAM_BG1_SHADED+30
.ec_eyes:
    ; 60 Hz Menacing Pulsing Crimson Terminator Eyes (CGRAM 184..191 -> offset +304..+318)!
    ; v12.5: When 60 Hz 3D Cryo-Laser (LASER_EN==3) crosses the eyes (y=80..108), flare BLAZING WHITE-HOT!
    lda !LASER_EN : cmp.w #3 : bne .ec_ey_norm
    lda !LASER_SY : cmp.w #80 : bcc .ec_ey_norm
    cmp.w #108 : bcs .ec_ey_norm
    lda #$39DF : sta.w !CGRAM_BG1_SHADED+304 : sta.w !CGRAM_BG1_SHADED+306
    lda #$5ADF : sta.w !CGRAM_BG1_SHADED+308 : sta.w !CGRAM_BG1_SHADED+310
    lda #$7FFF : sta.w !CGRAM_BG1_SHADED+312 : sta.w !CGRAM_BG1_SHADED+314
    bra .ec_done
.ec_ey_norm:
    lda !TEL_VBLANKS : asl a : asl a : and #$00FF : tax
    lda.w !SIN256_WRAM,x : and #$0080 : beq .ec_ep1
    ldx #$0000
.ec_e0:
    lda.w EndoEyeBrightLut,x : sta.w !CGRAM_BG1_SHADED+304,x
    inx : inx : cpx.w #12 : bne .ec_e0 ; preserve 190/191 white-hot laser core!
    bra .ec_done
.ec_ep1:
    ldx #$0000
.ec_e1:
    lda.w EndoEyePulseLut,x : sta.w !CGRAM_BG1_SHADED+304,x
    inx : inx : cpx.w #12 : bne .ec_e1
.ec_done:
    lda #$0001 : sta !BG1_PAL_REQ
    plb
    rts

EndoChromeMirrorLut:
    ; Sharp obsidian horizon -> deep steel -> icy cyan -> BLINDING WHITE SPECULAR -> steel reflection!
    dw $1442, $1C63, $28A6, $3D0A, $59AD, $7274, $7F9B, $7FFF
    dw $7FFF, $7F38, $6652, $414B, $2085, $1443, $20A7, $352B
EndoChromeDarkLut:
    dw $0C21, $1042, $1864, $24A6, $3509, $49AD, $5A31, $6ED6
    dw $6ED6, $5610, $3D2A, $2486, $1443, $0C21, $1444, $2086
EndoEyeBrightLut:
    dw $0409, $0831, $103A, $147F, $213F, $465F
EndoEyePulseLut:
    dw $0406, $0418, $082B, $0C38, $145F, $2D7F

; ============================================================================
; WramBuildHdmaTables: Double-Buffered 60 Hz HDMA Builder!
; Writes ONLY to Back Bank (!HDMA_BACK_BANK = $7E or $7F) & stages !HDMA_DESC!
; Reads static LUTs from $7E explicitly via lda.l $7E0000+... (100% DBR-safe!)
; ============================================================================
WramBuildHdmaTables:
    phb
    sep #$20
    lda.l $7E0000+!HDMA_BACK_BANK : pha : plb ; DBR = Back Bank ($7E or $7F)!
    rep #$30
    stz !HDMA_MASK

    ; ---- Ch 1 ($431x): INIDISP ($2100) Letterbox 16..207 OR CRT-Off Collapse! ----
    %stage_hdma(1, $00, $00, !HDMA_INIDISP)
    rep #$20
    lda !CRT_PHASE : bne + : jmp .ini_norm : +
    cmp.w #97 : bcc .ini_crt_v
    ; CRT-Off Horizontal Phase: 2-line pure white bar at y=111..112 using live !MASTER_BRIGHT for smooth 0.25s cool-out!
    sep #$20
    lda #111 : sta.w !HDMA_INIDISP+0 : lda #$00 : sta.w !HDMA_INIDISP+1
    lda #2   : sta.w !HDMA_INIDISP+2 : lda !MASTER_BRIGHT : sta.w !HDMA_INIDISP+3
    lda #1   : sta.w !HDMA_INIDISP+4 : lda #$00 : sta.w !HDMA_INIDISP+5
    stz.w !HDMA_INIDISP+6
    jmp .ini_arm
.ini_crt_v:
    lda.w #96 : sec : sbc !CRT_PHASE : cmp.w #1 : bcs .cv_ok : lda.w #1
.cv_ok:
    sta !NMI_T0
    lda.w #112 : sec : sbc !NMI_T0 : sta !NMI_T1
    lda !NMI_T0 : asl a : sta !NMI_T2
    sep #$20
    lda !NMI_T1 : sta.w !HDMA_INIDISP+0 : lda #$00 : sta.w !HDMA_INIDISP+1
    lda !NMI_T2 : cmp #128 : bcc .cv_1b
    sec : sbc #127 : pha
    lda #127 : sta.w !HDMA_INIDISP+2 : lda #$0F : sta.w !HDMA_INIDISP+3
    pla : sta.w !HDMA_INIDISP+4 : lda #$0F : sta.w !HDMA_INIDISP+5
    lda #1 : sta.w !HDMA_INIDISP+6 : lda #$00 : sta.w !HDMA_INIDISP+7
    stz.w !HDMA_INIDISP+8
    bra .ini_arm
.cv_1b:
    sta.w !HDMA_INIDISP+2 : lda #$0F : sta.w !HDMA_INIDISP+3
    lda #1 : sta.w !HDMA_INIDISP+4 : lda #$00 : sta.w !HDMA_INIDISP+5
    stz.w !HDMA_INIDISP+6
    bra .ini_arm
.ini_norm:
    sep #$20
    lda #16  : sta.w !HDMA_INIDISP+0 : lda #$00 : sta.w !HDMA_INIDISP+1
    lda #127 : sta.w !HDMA_INIDISP+2 : lda !MASTER_BRIGHT : sta.w !HDMA_INIDISP+3
    lda #65  : sta.w !HDMA_INIDISP+4 : lda !MASTER_BRIGHT : sta.w !HDMA_INIDISP+5
    lda #1   : sta.w !HDMA_INIDISP+6 : lda #$00 : sta.w !HDMA_INIDISP+7
    stz.w !HDMA_INIDISP+8
.ini_arm:
    lda !HDMA_MASK : ora #$02 : sta !HDMA_MASK ; Enable Ch 1!

    ; ---- Ch 2 ($432x): CGRAM 0 Backdrop (Mode $03 -> $2121/$2122) ----
    %stage_hdma(2, $03, $21, !HDMA_BG0)
    rep #$20
    lda !BG0_MODE : bne .has_bg0
    jmp .bg0_ink
.has_bg0:
    cmp.w #1 : beq .bg0_wb
    cmp.w #4 : beq .bg0_wb
    cmp.w #2 : bne + : jmp .bg0_sky : +
    cmp.w #5 : beq .bg0_crt_w
    cmp.w #6 : beq .bg0_blk
    jmp .bg0_copper

.bg0_crt_w:
    ; v11: Blazing #FFFFFF pure white CRT horizontal phosphor beam (masked to y=111..112 by Ch 1 INIDISP!)
    sep #$20
    lda #1 : sta.w !HDMA_BG0+0 : stz.w !HDMA_BG0+1 : stz.w !HDMA_BG0+2
    lda #$FF : sta.w !HDMA_BG0+3 : lda #$7F : sta.w !HDMA_BG0+4
    stz.w !HDMA_BG0+5
    lda !HDMA_MASK : ora #$04 : sta !HDMA_MASK
    jmp .bg0_done

.bg0_blk:
    ; v11: Pure jet-black #000000 backdrop for crisp CRT Power-On / Power-Off phosphor star-spark!
    sep #$20
    lda #1 : sta.w !HDMA_BG0+0 : stz.w !HDMA_BG0+1 : stz.w !HDMA_BG0+2
    stz.w !HDMA_BG0+3 : stz.w !HDMA_BG0+4
    stz.w !HDMA_BG0+5
    lda !HDMA_MASK : ora #$04 : sta !HDMA_MASK
    jmp .bg0_done

.bg0_ink:
    sep #$20
    lda #1 : sta.w !HDMA_BG0+0 : stz.w !HDMA_BG0+1 : stz.w !HDMA_BG0+2
    lda #$21 : sta.w !HDMA_BG0+3 : lda #$08 : sta.w !HDMA_BG0+4 ; Deep midnight ink #080810 ($0821)!
    stz.w !HDMA_BG0+5
    lda !HDMA_MASK : ora #$04 : sta !HDMA_MASK
    jmp .bg0_done

.bg0_wb:
    ; TRICK A: WRITING BARS — 64 hidden units h[1][0..63] x 3 scanlines = 192 lines!
    rep #$20
    inc !H_SCROLL
    lda !H_FLASH_TMR : beq .wb_nf : dec !H_FLASH_TMR
.wb_nf:
    sep #$20
    lda #16 : sta.w !HDMA_BG0+0 : stz.w !HDMA_BG0+1 : stz.w !HDMA_BG0+2
    stz.w !HDMA_BG0+3 : stz.w !HDMA_BG0+4
    ldx #$0005
    ldy #$0000
.wb_lp:
    rep #$20
    tya : clc : adc !H_SCROLL : and #$003F : sta !NMI_T0
    lda !BG0_MODE : cmp.w #4 : bne .wb_color
    lda !H_COLLAPSE : lsr a : lsr a : sta !NMI_T1
    tya : cmp !NMI_T1 : bcc .wb_ink_c
    lda.w #64 : sec : sbc !NMI_T1 : cmp !NMI_T1 : bcc .wb_ink_c
    sta !NMI_T2
    tya : cmp !NMI_T2 : bcs .wb_ink_c
.wb_color:
    lda !H_FLASH_TMR : beq .wb_mint
    lda !NMI_T0 : cmp.l $7E0000+!H_FLASH_IDX : bne .wb_mint
    lda !BG2_MODE : cmp.w #6 : beq .wb_twfl
    lda #$7FFF : bra .wb_wr
.wb_twfl:
    lda #$3EC8 : bra .wb_wr ; Soft emerald neuron pulse on Twist Live Proof (never blows out Piano Roll!)
.wb_ink_c:
    lda #$0000 : bra .wb_wr ; Collapse cleanly into pure #000000 pitch black for b2 Studio-Spotlight Reveal!
.wb_mint:
    ; v12.3: Drive Writing Bars from live neural-delta !H_ACT[i] (with gentle decay + top-5-band taper -> ZERO stuck top green line!)
    phx : ldx !NMI_T0
    lda.l $7E0000+!H_ACT,x : and #$00FF
    ; Smooth decay (-3 every odd VBlank) so firing neurons pulse brightly and breathe cleanly!
    pha
    lda !TEL_VBLANKS : and #$0001 : beq .wb_ndec
    pla : sec : sbc.w #3 : bpl .wb_stdec : lda #$0000
.wb_stdec:
    sep #$20 : sta.l $7E0000+!H_ACT,x : rep #$20 : bra .wb_lut
.wb_ndec:
    pla
.wb_lut:
    ; Gently taper top 6 bands (y=0..5, top 18 scanlines) so top edge never pins bright neon!
    cpy.w #6 : bcs .wb_notop
    lsr a
.wb_notop:
    lsr a : lsr a
    asl a : tax
    lda.l $7E0000+!MINT_RAMP_WRAM,x
    plx
.wb_wr:
    sta !NMI_T2
    sep #$20
    lda #3 : sta.w !HDMA_BG0,x : inx
    stz.w !HDMA_BG0,x : inx : stz.w !HDMA_BG0,x : inx
    lda !NMI_T2   : sta.w !HDMA_BG0,x : inx
    lda !NMI_T2+1 : sta.w !HDMA_BG0,x : inx
    iny : cpy.w #64 : beq + : jmp .wb_lp : +
    stz.w !HDMA_BG0,x
    lda !HDMA_MASK : ora #$04 : sta !HDMA_MASK
    jmp .bg0_done

.bg0_sky:
    ; Copper Sky Gradient (64 bands x 3 lines = 192 lines from SKY_ACT_WRAM)
    sep #$20
    lda #16 : sta.w !HDMA_BG0+0 : stz.w !HDMA_BG0+1 : stz.w !HDMA_BG0+2
    stz.w !HDMA_BG0+3 : stz.w !HDMA_BG0+4
    ldx #$0005
    ldy #$0000
.sky_lp:
    rep #$20
    tya : asl a : sta !NMI_T0 : asl a : clc : adc !NMI_T0 : phx : tax
    lda.l $7E0000+!SKY_ACT_WRAM,x : plx : sta !NMI_T2
    ; Pulse horizon glow on kick: bands 48..63 for Act I/V copper sky, bands 24..43 (y=88..145) for Act II Vaporwave horizon!
    lda !BG2_MODE : cmp.w #3 : beq .sky_vw_chk
    cpy.w #48 : bcc .sky_wr
    bra .sky_kchk
.sky_vw_chk:
    cpy.w #24 : bcc .sky_wr
    cpy.w #44 : bcs .sky_wr
.sky_kchk:
    lda !SKY_KICK_BOOST : beq .sky_wr
    ; Clamped per-channel BGR555 horizon brighten (+3 R, +1 G, +2 B for magenta/copper glow, ZERO overflow!)
    lda !NMI_T2 : and #$001F : clc : adc.w #3 : cmp.w #32 : bcc .sr_ok : lda.w #31
.sr_ok:
    sta !NMI_T0
    lda !NMI_T2 : and #$03E0 : clc : adc.w #$0020 : cmp.w #$0400 : bcc .sg_ok : lda.w #$03E0
.sg_ok:
    ora !NMI_T0 : sta !NMI_T0
    lda !NMI_T2 : xba : lsr a : lsr a : and #$001F : clc : adc.w #2 : cmp.w #32 : bcc .sb_ok : lda.w #31
.sb_ok:
    asl a : asl a : xba : ora !NMI_T0 : sta !NMI_T2
.sky_wr:
    sep #$20
    lda #3 : sta.w !HDMA_BG0,x : inx
    stz.w !HDMA_BG0,x : inx : stz.w !HDMA_BG0,x : inx
    lda !NMI_T2   : sta.w !HDMA_BG0,x : inx
    lda !NMI_T2+1 : sta.w !HDMA_BG0,x : inx
    iny : cpy.w #64 : beq + : jmp .sky_lp : +
    stz.w !HDMA_BG0,x
    lda !HDMA_MASK : ora #$04 : sta !HDMA_MASK
    jmp .bg0_done

.bg0_copper:
    ; Bouncing Classic Copper Bars (v12: clamped strictly to y=46..175 with dark #04050B top/bottom HUD bands!)
    sep #$20
    lda #16 : sta.w !HDMA_BG0+0 : stz.w !HDMA_BG0+1 : stz.w !HDMA_BG0+2
    stz.w !HDMA_BG0+3 : stz.w !HDMA_BG0+4
    ldx #$0005 : ldy #$0000
.cb_init:
    sep #$20
    lda #3 : sta.w !HDMA_BG0,x : inx
    stz.w !HDMA_BG0,x : inx : stz.w !HDMA_BG0,x : inx
    lda #$20 : sta.w !HDMA_BG0,x : inx
    lda #$04 : sta.w !HDMA_BG0,x : inx ; Deep obsidian #04050B behind Top HUD & Bottom Winamp!
    iny : cpy.w #64 : bne .cb_init
    stz.w !HDMA_BG0,x

    ; Stamp 6 bouncing rainbow/copper raster bars strictly inside bands 10..50 (y=46..177 — ZERO HUD clash!)
    rep #$30
    stz !NMI_T0
.cb_bar:
    lda !NMI_T0 : asl a : asl a : asl a : asl a : asl a ; bar * 32 phase spacing
    clc : adc !TEL_VBLANKS : clc : adc !TEL_VBLANKS : and #$00FF : tax
    lda.l $7E0000+!SIN256_WRAM,x : and #$00FF : bit #$0080 : beq .cbp : ora #$FF00
.cbp:
    cmp #$8000 : ror a : cmp #$8000 : ror a ; -32..+31 -> scale to ±18 around center band 30 (12..48!)
    cmp #$8000 : ror a : sta !NMI_T1        ; ±16
    clc : adc.w #30                         ; 14..46 -> 4 bands hit 14..49 (y=58..165, 100% clear of y=16..45 & y=184..207!)
    cmp.w #10 : bcs .cby_lo : lda.w #10
.cby_lo:
    cmp.w #50 : bcc .cby_ok : lda.w #50
.cby_ok:
    sta !NMI_T1 : asl a : asl a : clc : adc !NMI_T1 : clc : adc.w #8 : tay
    ; Profile offset = (bar % !A_COP_BARS_CNT) * 24!
    lda !NMI_T0
.cp_mod:
    cmp.w #!A_COP_BARS_CNT : bcc .cp_ok : sec : sbc.w #!A_COP_BARS_CNT : bra .cp_mod
.cp_ok:
    asl a : asl a : asl a : sta !NMI_T2 : asl a : clc : adc !NMI_T2 : tax
    lda.w #4 : sta !NMI_T3
.cb_st_lp:
    lda.l $7E0000+!COP_BARS_WRAM+2,x
    sep #$20 : sta.w !HDMA_BG0,y : xba : sta.w !HDMA_BG0+1,y : rep #$20
    tya : clc : adc.w #5 : tay
    txa : clc : adc.w #6 : tax
    dec !NMI_T3 : bne .cb_st_lp
    inc !NMI_T0 : lda !NMI_T0 : cmp.w #6 : bcs + : jmp .cb_bar : +
    sep #$20 : lda !HDMA_MASK : ora #$04 : sta !HDMA_MASK

.bg0_done:
    ; ---- Ch 4 ($434x): BG2HOFS ($210F) — Logo Flag-Wave / 3-Band Stars / Axelay Banking / Blueprint Split! ----
    rep #$20
    lda !BG2_MODE : bne + : jmp .bg2_hdma_done : +
    cmp.w #1 : bne + : jmp .h_logo : +
    cmp.w #2 : bne + : jmp .h_stars : +
    cmp.w #3 : bne + : jmp .h_trench : +
    cmp.w #4 : bne + : jmp .h_bp : +
    cmp.w #5 : bne + : jmp .h_stars : +
    jmp .bg2_hdma_done

.h_logo:
    %stage_hdma(4, $02, $0F, !HDMA_BG2HOFS)
    rep #$20 : lda !SCROLL_EN : bne .hl_no_v
    %stage_hdma(3, $02, $10, !HDMA_BG2VOFS) ; Act I: Ch 3 drives 60 FPS beat-breathing wireframe peaks!
.hl_no_v:
    jsl $7EA02C                              ; V5BuildRidgeHdma (14-band Pouet parallax+wave HOFS & breathing VOFS!)
    ; Copper-Through-Logo (y=16..55, CGRAM 17/18..20) + Act V Scroller Copper-Gold (y=176..207, CGRAM 227..230)!
    jsr WramBuildLogoCopperHdma
    jmp .bg2_hdma_done

.h_stars:
    %stage_hdma(4, $02, $0F, !HDMA_BG2HOFS)
    rep #$20
    lda !BG2_MODE : cmp.w #5 : beq .hs_warp
    lda !TEL_VBLANKS : lsr a : sta !NMI_T0
    lda !TEL_VBLANKS : sta !NMI_T1
    asl a : sta !NMI_T2
    bra .hs_wr
.hs_warp:
    ; Act IV High-Speed Hyperspace Warp Streaks (4x faster multi-band parallax!)
    lda !TEL_VBLANKS : asl a : sta !NMI_T0
    asl a : sta !NMI_T1
    asl a : sta !NMI_T2
.hs_wr:
    ; Split-screen lock: y=0..39 LOCKED 0 (v12 Scope rows 3..4!), y=40..183 3-band stars, y=184..207 LOCKED 0 (Winamp!)
    sep #$20
    lda #40 : sta.w !HDMA_BG2HOFS+0  : stz.w !HDMA_BG2HOFS+1  : stz.w !HDMA_BG2HOFS+2
    lda #40 : sta.w !HDMA_BG2HOFS+3  : lda !NMI_T0 : sta.w !HDMA_BG2HOFS+4  : lda !NMI_T0+1 : sta.w !HDMA_BG2HOFS+5
    lda #52 : sta.w !HDMA_BG2HOFS+6  : lda !NMI_T1 : sta.w !HDMA_BG2HOFS+7  : lda !NMI_T1+1 : sta.w !HDMA_BG2HOFS+8
    lda #52 : sta.w !HDMA_BG2HOFS+9  : lda !NMI_T2 : sta.w !HDMA_BG2HOFS+10 : lda !NMI_T2+1 : sta.w !HDMA_BG2HOFS+11
    lda #24 : sta.w !HDMA_BG2HOFS+12 : stz.w !HDMA_BG2HOFS+13 : stz.w !HDMA_BG2HOFS+14
    stz.w !HDMA_BG2HOFS+15
    lda !HDMA_MASK : ora #$10 : sta !HDMA_MASK
    jmp .bg2_hdma_done

.h_bp:
    ; Act III Cyberdyne CAD Blueprint: y=0..39 LOCKED (v12 centered Scope!), y=40..183 smooth CAD scroll, y=184..207 LOCKED (Winamp!)
    %stage_hdma(4, $02, $0F, !HDMA_BG2HOFS)
    rep #$20
    lda !TEL_VBLANKS : lsr a : sta !NMI_T0
    sep #$20
    lda #40  : sta.w !HDMA_BG2HOFS+0  : stz.w !HDMA_BG2HOFS+1  : stz.w !HDMA_BG2HOFS+2
    lda #127 : sta.w !HDMA_BG2HOFS+3  : lda !NMI_T0 : sta.w !HDMA_BG2HOFS+4  : lda !NMI_T0+1 : sta.w !HDMA_BG2HOFS+5
    lda #17  : sta.w !HDMA_BG2HOFS+6  : lda !NMI_T0 : sta.w !HDMA_BG2HOFS+7  : lda !NMI_T0+1 : sta.w !HDMA_BG2HOFS+8
    lda #24  : sta.w !HDMA_BG2HOFS+9  : stz.w !HDMA_BG2HOFS+10 : stz.w !HDMA_BG2HOFS+11
    stz.w !HDMA_BG2HOFS+12
    lda !HDMA_MASK : ora #$10 : sta !HDMA_MASK ; Ch 4 only!
    jmp .bg2_hdma_done

.h_trench:
    ; v12.9 Upgrade #7: 3-Depth Vaporwave Parallax City + Sliced Sun + Axelay Neon Grid!
    ;   y=  0.. 47 (48 lines): LOCKED (Oscilloscope)
    ;   y= 48.. 55 ( 8 lines): Stars slow drift (0.125x)
    ;   y= 56.. 95 (40 lines): Sliced Outrun Sun + Distant Violet Spires (0.375x parallax!)
    ;   y= 96..135 (40 lines): Foreground Neon Skyscrapers (1.0x scroll + subtle kick VOFS breath!)
    ;   y=136..139 ( 4 lines): Horizon transition (1.0x scroll, VOFS=-1 pinned!)
    ;   y=140..183 (44 lines): 22x2 Vaporwave Perspective Grid Floor + Axelay banking!
    ;   y=184..207 (24 lines): LOCKED (Winamp EQ)
    %stage_hdma(3, $02, $10, !HDMA_BG2VOFS)
    %stage_hdma(4, $02, $0F, !HDMA_BG2HOFS)
    rep #$20
    lda !TEL_VBLANKS : lsr a : lsr a : and #$0007
    sta !NMI_T0 : asl a : asl a : asl a : sta !NMI_T1
    lda !NMI_T0 : xba : lsr a : clc : adc !NMI_T1 : sta !NMI_T2 ; trench VOFS frame offset!
    ; Compute 3 parallax HOFS speeds: stars (t>>3), distant sun/spires (0.375*t), fg city (1.0*t)!
    lda !TEL_VBLANKS : lsr a : lsr a : sta !NMI_T0              ; 0.25*t
    lsr a : sta !NMI_T1                                         ; 0.125*t (stars!)
    clc : adc !NMI_T0 : sta !NMI_T0                             ; 0.375*t (sun + distant spires!)
    ; Subtle beat-synced vertical breath on foreground skyscrapers: VOFS = $FFFF + (kick>>5) (0..+3 px!)
    lda !SPC_KICK_ENVX : lsr a : lsr a : lsr a : lsr a : lsr a
    clc : adc #$FFFF : sta !NMI_T3                              ; fg city VOFS!

    sep #$20
    ; VOFS header: y=0..95 locked -1 (96 lines), y=96..135 kick-breathing fg towers (40 lines), y=136..139 horizon -1 (4 lines)!
    lda #96 : sta.w !HDMA_BG2VOFS+0 : lda #$FF : sta.w !HDMA_BG2VOFS+1 : sta.w !HDMA_BG2VOFS+2
    lda #40 : sta.w !HDMA_BG2VOFS+3 : lda !NMI_T3 : sta.w !HDMA_BG2VOFS+4 : lda !NMI_T3+1 : sta.w !HDMA_BG2VOFS+5
    lda #4  : sta.w !HDMA_BG2VOFS+6 : lda #$FF : sta.w !HDMA_BG2VOFS+7 : sta.w !HDMA_BG2VOFS+8

    ; HOFS header: y=0..47 locked 0 (48), y=48..55 stars (8), y=56..95 sun/spires (40), y=96..139 fg city (44)!
    lda #48 : sta.w !HDMA_BG2HOFS+0 : stz.w !HDMA_BG2HOFS+1 : stz.w !HDMA_BG2HOFS+2
    lda #8  : sta.w !HDMA_BG2HOFS+3 : lda !NMI_T1 : sta.w !HDMA_BG2HOFS+4 : lda !NMI_T1+1 : sta.w !HDMA_BG2HOFS+5
    lda #40 : sta.w !HDMA_BG2HOFS+6 : lda !NMI_T0 : sta.w !HDMA_BG2HOFS+7 : lda !NMI_T0+1 : sta.w !HDMA_BG2HOFS+8
    lda #44 : sta.w !HDMA_BG2HOFS+9 : lda !TEL_VBLANKS : sta.w !HDMA_BG2HOFS+10 : lda !TEL_VBLANKS+1 : sta.w !HDMA_BG2HOFS+11

    ldx #$0009               ; VOFS cursor = 9, HOFS cursor = 12 (handle offset +3 for HOFS!)
    ldy #$0000
.tr_lp:
    rep #$20
    tya : asl a : asl a : clc : adc !NMI_T2 : phx : tax
    lda.l $7E0000+!TRENCH_VOFS_WRAM,x : plx : sta !NMI_T0
    sep #$20
    lda #2 : sta.w !HDMA_BG2VOFS,x : lda !NMI_T0 : sta.w !HDMA_BG2VOFS+1,x : lda !NMI_T0+1 : sta.w !HDMA_BG2VOFS+2,x
    ; Dramatic signed Axelay horizon banking skew driven by !YAW_VEL (-16..+16)!
    rep #$20
    tya : asl a : asl a : phx : tax
    lda.l $7E0000+!TRENCH_SKEW_WRAM,x : plx
    lsr a : lsr a : lsr a : lsr a : lsr a
    sta !NMI_T1
    lda !YAW_VEL : bpl .tr_pos
    eor #$FFFF : inc a : cmp.w #5 : bcc .tr_neg1
    asl !NMI_T1
.tr_neg1:
    lda !NMI_T1 : eor #$FFFF : inc a : sta !NMI_T1 : bra .tr_bk_ok
.tr_pos:
    cmp.w #5 : bcc .tr_bk_ok
    asl !NMI_T1
    cmp.w #10 : bcc .tr_bk_ok
    asl !NMI_T1
.tr_bk_ok:
    sep #$20
    lda #2 : sta.w !HDMA_BG2HOFS+3,x : lda !NMI_T1 : sta.w !HDMA_BG2HOFS+4,x : lda !NMI_T1+1 : sta.w !HDMA_BG2HOFS+5,x
    inx : inx : inx
    iny : cpy.w #22 : bne .tr_lp             ; 22 x 2 = 44 lines (y=140..183)!
    ; Snap cleanly @ y=184..207 to BG2VOFS=-1, BG2HOFS=0 for Full-Width 32-Band Winamp Spectrum!
    lda #24  : sta.w !HDMA_BG2VOFS,x   : lda #$FF : sta.w !HDMA_BG2VOFS+1,x : sta.w !HDMA_BG2VOFS+2,x
    lda #24  : sta.w !HDMA_BG2HOFS+3,x : stz.w !HDMA_BG2HOFS+4,x : stz.w !HDMA_BG2HOFS+5,x
    inx : inx : inx
    stz.w !HDMA_BG2VOFS,x : stz.w !HDMA_BG2HOFS+3,x
    lda !HDMA_MASK : ora #$18 : sta !HDMA_MASK ; Enable Ch 3 + Ch 4!

.bg2_hdma_done:
    ; ---- Ch 5 ($435x): BG1HOFS ($210D) Sine Melt (1) / Whip-Pan (2) / Roll Shear (3) / 4D Spacetime Lensing (4)! ----
    rep #$20
    lda !BG1_FX_MODE : bne + : jmp .chk_laser : +
    %stage_hdma(5, $02, $0D, !HDMA_BG1HOFS)
    rep #$20 : lda !BG1_FX_MODE : cmp.w #4 : bne + : jmp .mlt_4d : +
    sep #$20
    lda #48 : sta.w !HDMA_BG1HOFS+0 : stz.w !HDMA_BG1HOFS+1 : stz.w !HDMA_BG1HOFS+2
    ldx #$0003 : ldy #$0000
.mlt_lp:
    rep #$20
    ; BG1_FX_MODE == 3: 60 Hz Pseudo-Roll Tilt Shear ((y - 16) >> 1, signed by YAW_VEL)!
    lda !BG1_FX_MODE : cmp.w #3 : bne .mlt_sin
    tya : sec : sbc.w #16 : cmp #$8000 : ror a
    bit !YAW_VEL : bpl .mlt_st0
    eor #$FFFF : inc a
.mlt_st0:
    bra .mp_st
.mlt_sin:
    tya : asl a : asl a : asl a : clc : adc !TEL_VBLANKS : clc : adc !TEL_VBLANKS : and #$00FF
    phx : tax : lda.l $7E0000+!SIN256_WRAM,x : and #$00FF : bit #$0080 : beq .mp : ora #$FF00
.mp:
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a
    ; BG1_FX_MODE == 2 (Whip-Pan Smear): keep full ±16 px kinetic speed-streak! Else ±8 px melt!
    pha : lda !BG1_FX_MODE : cmp.w #2 : beq .mp_w
    pla : cmp #$8000 : ror a : bra .mp_st_p
.mp_w:
    pla
.mp_st_p:
    plx
.mp_st:
    sta !NMI_T0
    sep #$20
    lda #4 : sta.w !HDMA_BG1HOFS,x : inx
    lda !NMI_T0 : sta.w !HDMA_BG1HOFS,x : inx
    lda !NMI_T0+1 : sta.w !HDMA_BG1HOFS,x : inx
    iny : cpy.w #32 : bne .mlt_lp
    stz.w !HDMA_BG1HOFS,x
    lda !HDMA_MASK : ora #$20 : sta !HDMA_MASK ; Enable Ch 5!
    jmp .chk_laser

.mlt_4d:
    ; BG1_FX_MODE == 4: Full-Screen 192-line Non-Euclidean Spacetime Lensing (y=16..207, 48 bands x 4 lines)!
    ; MELT_AMP==0 -> wild Willy-Wonka ±16 px curving S-wave; MELT_AMP!=0 -> gentle ±8 px hyperbolic ripple!
    sep #$20
    lda #16 : sta.w !HDMA_BG1HOFS+0 : stz.w !HDMA_BG1HOFS+1 : stz.w !HDMA_BG1HOFS+2
    ldx #$0003
    rep #$20 : stz !NMI_T2   ; band = 0..47
.mlt4_lp:
    rep #$20
    lda !NMI_T2 : asl a : sta !NMI_T1 : asl a : clc : adc !NMI_T1 ; band * 6
    clc : adc !TEL_VBLANKS : clc : adc !TEL_VBLANKS : clc : adc !TEL_VBLANKS : clc : adc !TEL_VBLANKS
    and #$00FF : phx : tax
    lda.l $7E0000+!SIN256_WRAM,x : and #$00FF : bit #$0080 : beq .m4p : ora #$FF00
.m4p:
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a ; ±16 px
    plx
    ldy !MELT_AMP : beq .m4_st
    cmp #$8000 : ror a                                           ; ±8 px gentle mirror ripple!
.m4_st:
    sta !NMI_T0
    sep #$20
    lda #4 : sta.w !HDMA_BG1HOFS,x : inx
    lda !NMI_T0 : sta.w !HDMA_BG1HOFS,x : inx
    lda !NMI_T0+1 : sta.w !HDMA_BG1HOFS,x : inx
    rep #$20 : inc !NMI_T2 : lda !NMI_T2 : cmp.w #48 : bne .mlt4_lp
    sep #$20 : stz.w !HDMA_BG1HOFS,x
    lda !HDMA_MASK : ora #$20 : sta !HDMA_MASK
    bra .chk_laser

.chk_laser:
    ; ---- Ch 6 + Ch 7: Smooth 60 FPS Electric-Cyan/White Laser (2=b4 Peel, 3=Act III 3D Cryo-Laser Quench!) ----
    rep #$20
    lda !LASER_EN : bne + : jmp .chk_shadow_hdma : +
    ; v12.7 Fix #4: LASER_EN==3 drives !LASER_SY monotonically every VBlank at silky 60.099 FPS from !QUENCH_VBL!
    ;   MUST use long $7E0000+!QUENCH_VBL because DBR alternates $7E/$7F inside WramBuildHdmaTables!
    cmp.w #3 : bne .ls_chase
    lda.l $7E0000+!QUENCH_VBL : cmp.w #150 : bcs .lq_cap
    inc a : sta.l $7E0000+!QUENCH_VBL
.lq_cap:
    cmp.w #80 : bcs .lq_hi
    ; q < 80: y = 54 + (q >> 1) + (q >> 3) (exact ±1px match to GSU V_CUT_SY across forehead & eyes!)
    lsr a : sta !NMI_T1
    lsr a : lsr a : clc : adc !NMI_T1 : clc : adc.w #54 : sta !LASER_SY : bra .ls_ok
.lq_hi:
    ; q >= 80: y = 104 + ((q-80) >> 1) + ((q-80) >> 2) (exact ±1px match across cheeks, nose & chin!)
    sec : sbc.w #80 : lsr a : sta !NMI_T1
    lsr a : clc : adc !NMI_T1 : clc : adc.w #104 : sta !LASER_SY : bra .ls_ok
.ls_chase:
    ; LASER_EN==2 (b4 Cyan Peel): track LASER_TARGET_Y smoothly!
    lda !LASER_TARGET_Y : sec : sbc !LASER_SY
    beq .ls_ok
    bmi .ls_neg
    cmp.w #16 : bcs .ls_snap
    cmp.w #3  : bcc .ls_snap
    lda !LASER_SY : clc : adc.w #3 : sta !LASER_SY : bra .ls_ok
.ls_neg:
    eor #$FFFF : inc a
    cmp.w #16 : bcs .ls_snap
    cmp.w #3  : bcc .ls_snap
    lda !LASER_SY : sec : sbc.w #3 : sta !LASER_SY : bra .ls_ok
.ls_snap:
    lda !LASER_TARGET_Y : sta !LASER_SY
.ls_ok:
    lda !LASER_SY : cmp.w #20 : bcs .ls_lo : lda.w #20
.ls_lo:
    cmp.w #200 : bcc .ls_hi : lda.w #200
.ls_hi:
    sta !NMI_T0
    ; v12.5: Electric-Cyan + White-Hot Core Laser (LASER_EN==2 b4 Cyan Peel, LASER_EN==3 Act III 3D Cryo-Laser Quench!)
.ls_cyan_setup:
    %stage_hdma(6, $00, $32, !HDMA_COLDATA) ; Ch 6 -> $2132 COLDATA
    %stage_hdma(7, $00, $31, !HDMA_CGADSUB) ; Ch 7 -> $2131 CGADSUB

    ldx #$0000
    rep #$20
    lda !NMI_T0 : cmp.w #128 : bcc .ls_1seg
    sec : sbc.w #127 : sta !NMI_T1
    sep #$20
    lda #127 : sta.w !HDMA_COLDATA,x : sta.w !HDMA_CGADSUB,x : inx
    lda #$E0 : sta.w !HDMA_COLDATA,x : lda #$00 : sta.w !HDMA_CGADSUB,x : inx
    lda !NMI_T1 : bra .ls_w2
.ls_1seg:
    sep #$20
.ls_w2:
    sta.w !HDMA_COLDATA,x : sta.w !HDMA_CGADSUB,x : inx
    lda #$E0 : sta.w !HDMA_COLDATA,x : lda #$00 : sta.w !HDMA_CGADSUB,x : inx
    ; Electric Cyan + White-Hot Core 2D->3D Scanner Beam + Ch 4 ($212C) 1-scanline BG1/BG2 peel!
    sep #$20
    lda #1   : sta.w !HDMA_COLDATA,x : sta.w !HDMA_CGADSUB,x : inx
    lda #$DF : sta.w !HDMA_COLDATA,x : lda #$23 : sta.w !HDMA_CGADSUB,x : inx ; Pure Electric Cyan halo above!
    lda #2   : sta.w !HDMA_COLDATA,x : sta.w !HDMA_CGADSUB,x : inx
    lda #$FF : sta.w !HDMA_COLDATA,x : lda #$23 : sta.w !HDMA_CGADSUB,x : inx ; Blinding White-Hot core!
    lda #1   : sta.w !HDMA_COLDATA,x : sta.w !HDMA_CGADSUB,x : inx
    lda #$D4 : sta.w !HDMA_COLDATA,x : lda #$23 : sta.w !HDMA_CGADSUB,x : inx ; Electric Cyan halo below!
    lda #1   : sta.w !HDMA_COLDATA,x : sta.w !HDMA_CGADSUB,x : inx
    lda #$E0 : sta.w !HDMA_COLDATA,x : lda #$00 : sta.w !HDMA_CGADSUB,x : inx ; Pure un-tinted BG1+BG2 below!
    stz.w !HDMA_COLDATA,x : stz.w !HDMA_CGADSUB,x
    ; v12.5: LASER_EN==3 (Act III 3D Cryo-Laser Quench) keeps FULL BG1+BG2 visible -> skip Ch 4 $212C peel!
    rep #$20 : lda !LASER_EN : cmp.w #3 : bne .lc_peel_ch4
    sep #$20 : lda !HDMA_MASK : ora #$C0 : sta !HDMA_MASK
    jmp .hdma_exit
.lc_peel_ch4:
    ; Stage Ch 4 -> $212C (TM): lines 0..LASER_SY-1 = $11 (BG1 3DGS Chrome!), lines LASER_SY.. = $12 (BG2 2D Pixel Art!)
    %stage_hdma(4, $00, $2C, !HDMA_BG2HOFS)
    ldx #$0000
    rep #$20
    lda !NMI_T0 : cmp.w #128 : bcc .lc_1seg
    sec : sbc.w #127 : sta !NMI_T1
    sep #$20
    lda #127 : sta.w !HDMA_BG2HOFS,x : inx : lda #$11 : sta.w !HDMA_BG2HOFS,x : inx
    lda !NMI_T1 : bra .lc_w2
.lc_1seg:
    sep #$20
.lc_w2:
    sta.w !HDMA_BG2HOFS,x : inx : lda #$11 : sta.w !HDMA_BG2HOFS,x : inx
    lda #1   : sta.w !HDMA_BG2HOFS,x : inx : lda #$12 : sta.w !HDMA_BG2HOFS,x : inx
    stz.w !HDMA_BG2HOFS,x
    lda !HDMA_MASK : ora #$D0 : sta !HDMA_MASK ; Enable Ch 4 + Ch 6 + Ch 7!
    jmp .hdma_exit

.chk_shadow_hdma:
    ; ---- Act II Ch 7 -> CGADSUB ($2131): Translucent drop shadow ONLY on y=148..155 (clears chrome 1994 @ y=156..187!) ----
    rep #$20
    lda !SHADOW_EN : beq .hdma_exit
    lda !FLASH_LEVEL : bne .hdma_exit ; don't override drop flash!
    %stage_hdma(7, $00, $31, !HDMA_CGADSUB)
    sep #$20
    lda #127 : sta.w !HDMA_CGADSUB+0 : lda #$00 : sta.w !HDMA_CGADSUB+1 ; y=0..126 opaque
    lda #21  : sta.w !HDMA_CGADSUB+2 : lda #$00 : sta.w !HDMA_CGADSUB+3 ; y=127..147 opaque
    lda #8   : sta.w !HDMA_CGADSUB+4 : lda #$50 : sta.w !HDMA_CGADSUB+5 ; y=148..155 HALF-ADD shadow on OBJ!
    lda #1   : sta.w !HDMA_CGADSUB+6 : lda #$00 : sta.w !HDMA_CGADSUB+7 ; y=156..207 100% OPAQUE chrome 1994!
    stz.w !HDMA_CGADSUB+8
    lda !HDMA_MASK : ora #$80 : sta !HDMA_MASK ; Enable Ch 7!

.hdma_exit:
    ; Flip ping-pong Back Bank ($7E <-> $7F) for the NEXT frame's builder!
    sep #$20
    lda.l $7E0000+!HDMA_BACK_BANK : eor #$01 : sta.l $7E0000+!HDMA_BACK_BANK
    plb
    rts

; ---- WramBuildLogoCopperHdma: CGRAM 17..20 (Logo y=16..55) + Act V Scroller CGRAM 227..230 (y=176..207)! ----
; Called with DBR = Back Bank ($7E or $7F)!
WramBuildLogoCopperHdma:
    ; v12.9: In Act I (!SCROLL_EN==0), Ch 3 is dedicated to 60 FPS breathing wireframe peaks (BG2VOFS),
    ;        so drive Logo Copper Sweep CGRAM 18..20 on Ch 5/6/7 (CGRAM 17 keeps crisp dark copper base)!
    ;        In Act V (!SCROLL_EN!=0), keep full 4-ch Ch 3/5/6/7 for Logo + Scroller Copper Sweep!
    rep #$20 : lda !SCROLL_EN : beq .lc_3ch
    %stage_hdma(3, $03, $21, !HDMA_CGR_A) ; Ch 3: addr + c0
    %stage_hdma(5, $02, $22, !HDMA_CGR_B) ; Ch 5: c1
    %stage_hdma(6, $02, $22, !HDMA_CGR_C) ; Ch 6: c2
    %stage_hdma(7, $02, $22, !HDMA_CGR_D) ; Ch 7: c3
    bra .lc_init_hdr
.lc_3ch:
    %stage_hdma(5, $03, $21, !HDMA_CGR_A) ; Ch 5: addr=18 + c1
    %stage_hdma(6, $02, $22, !HDMA_CGR_C) ; Ch 6: c2
    %stage_hdma(7, $02, $22, !HDMA_CGR_D) ; Ch 7: c3
.lc_init_hdr:

    ; Skip first 16 letterbox lines
    sep #$20
    lda #16 : sta.w !HDMA_CGR_A+0
    lda #17 : ldx !SCROLL_EN : bne .lc_a0 : lda #18
.lc_a0:
    sta.w !HDMA_CGR_A+1 : sta.w !HDMA_CGR_A+2
    stz.w !HDMA_CGR_A+3 : stz.w !HDMA_CGR_A+4
    lda #16 : sta.w !HDMA_CGR_B+0 : stz.w !HDMA_CGR_B+1 : stz.w !HDMA_CGR_B+2
    lda #16 : sta.w !HDMA_CGR_C+0 : stz.w !HDMA_CGR_C+1 : stz.w !HDMA_CGR_C+2
    lda #16 : sta.w !HDMA_CGR_D+0 : stz.w !HDMA_CGR_D+1 : stz.w !HDMA_CGR_D+2

    ldx #$0005               ; cursor A (5 B/entry)
    ldy #$0003               ; cursor B/C/D (3 B/entry)
    rep #$20 : stz !NMI_T0   ; band 0..19 (2 lines each = 40 lines y=16..55!)
.lc_lp:
    rep #$20
    lda !NMI_T0 : asl a : clc : adc !TEL_VBLANKS : and #$003F
    asl a : asl a : asl a    ; idx * 8 bytes (4 u16 colors!)
    phx : tax
    lda.l $7E0000+!LOGO_COP_WRAM+0,x : sta !NMI_T1
    lda.l $7E0000+!LOGO_COP_WRAM+2,x : sta !NMI_T2
    lda.l $7E0000+!LOGO_COP_WRAM+4,x : sta !NMI_T3
    lda.l $7E0000+!LOGO_COP_WRAM+6,x : sta.l $7E279C
    plx
    sep #$20
    lda #2 : sta.w !HDMA_CGR_A,x : inx
    lda !SCROLL_EN : beq .lc_a18
    lda #17 : sta.w !HDMA_CGR_A,x : inx : sta.w !HDMA_CGR_A,x : inx
    lda !NMI_T1 : sta.w !HDMA_CGR_A,x : inx : lda !NMI_T1+1 : sta.w !HDMA_CGR_A,x : inx
    bra .lc_wr_bcd
.lc_a18:
    lda #18 : sta.w !HDMA_CGR_A,x : inx : sta.w !HDMA_CGR_A,x : inx
    lda !NMI_T2 : sta.w !HDMA_CGR_A,x : inx : lda !NMI_T2+1 : sta.w !HDMA_CGR_A,x : inx
.lc_wr_bcd:

    lda #2 : sta.w !HDMA_CGR_B,y : sta.w !HDMA_CGR_C,y : sta.w !HDMA_CGR_D,y : iny
    lda !NMI_T2 : sta.w !HDMA_CGR_B,y : lda !NMI_T3 : sta.w !HDMA_CGR_C,y : lda.l $7E279C : sta.w !HDMA_CGR_D,y : iny
    lda !NMI_T2+1 : sta.w !HDMA_CGR_B,y : lda !NMI_T3+1 : sta.w !HDMA_CGR_C,y : lda.l $7E279D : sta.w !HDMA_CGR_D,y : iny
    rep #$20
    inc !NMI_T0 : lda !NMI_T0 : cmp.w #20 : bcs + : jmp .lc_lp : +

    ; In Act V (!SCROLL_EN != 0), append 120-line gap (y=56..175) + 16x2 copper-gold scroller sweep (y=176..207)!
    lda !SCROLL_EN : bne + : jmp .lc_term : +
    sep #$20
    lda #120 : sta.w !HDMA_CGR_A,x : inx
    lda #227 : sta.w !HDMA_CGR_A,x : inx : sta.w !HDMA_CGR_A,x : inx
    lda.l $7E0000+!SCR_GRAD_WRAM+4 : sta.w !HDMA_CGR_A,x : inx
    lda.l $7E0000+!SCR_GRAD_WRAM+5 : sta.w !HDMA_CGR_A,x : inx
    lda #120 : sta.w !HDMA_CGR_B,y : sta.w !HDMA_CGR_C,y : sta.w !HDMA_CGR_D,y : iny
    lda.l $7E0000+!SCR_GRAD_WRAM+6  : sta.w !HDMA_CGR_B,y
    lda.l $7E0000+!SCR_GRAD_WRAM+8  : sta.w !HDMA_CGR_C,y
    lda.l $7E0000+!SCR_GRAD_WRAM+10 : sta.w !HDMA_CGR_D,y : iny
    lda.l $7E0000+!SCR_GRAD_WRAM+7  : sta.w !HDMA_CGR_B,y
    lda.l $7E0000+!SCR_GRAD_WRAM+9  : sta.w !HDMA_CGR_C,y
    lda.l $7E0000+!SCR_GRAD_WRAM+11 : sta.w !HDMA_CGR_D,y : iny

    rep #$20 : stz !NMI_T0   ; scroller band 0..15 (row = band*2, stride = 28 B/band!)
.sc_g_lp:
    rep #$20
    ; offset = band * 28 = band*32 - band*4
    lda !NMI_T0 : asl a : asl a : sta !NMI_T1
    asl a : asl a : asl a : sec : sbc !NMI_T1
    phx : tax
    lda.l $7E0000+!SCR_GRAD_WRAM+4,x  : sta !NMI_T1
    lda.l $7E0000+!SCR_GRAD_WRAM+6,x  : sta !NMI_T2
    lda.l $7E0000+!SCR_GRAD_WRAM+8,x  : sta !NMI_T3
    lda.l $7E0000+!SCR_GRAD_WRAM+10,x : sta.l $7E279C
    plx
    sep #$20
    lda #2 : sta.w !HDMA_CGR_A,x : inx
    lda #227 : sta.w !HDMA_CGR_A,x : inx : sta.w !HDMA_CGR_A,x : inx
    lda !NMI_T1 : sta.w !HDMA_CGR_A,x : inx : lda !NMI_T1+1 : sta.w !HDMA_CGR_A,x : inx

    lda #2 : sta.w !HDMA_CGR_B,y : sta.w !HDMA_CGR_C,y : sta.w !HDMA_CGR_D,y : iny
    lda !NMI_T2 : sta.w !HDMA_CGR_B,y : lda !NMI_T3 : sta.w !HDMA_CGR_C,y : lda.l $7E279C : sta.w !HDMA_CGR_D,y : iny
    lda !NMI_T2+1 : sta.w !HDMA_CGR_B,y : lda !NMI_T3+1 : sta.w !HDMA_CGR_C,y : lda.l $7E279D : sta.w !HDMA_CGR_D,y : iny
    rep #$20
    inc !NMI_T0 : lda !NMI_T0 : cmp.w #16 : bcs + : jmp .sc_g_lp : +

.lc_term:
    sep #$20
    stz.w !HDMA_CGR_A,x
    lda #$00 : sta.w !HDMA_CGR_B,y : sta.w !HDMA_CGR_C,y : sta.w !HDMA_CGR_D,y
    lda !SCROLL_EN : beq .lc_m3
    lda !HDMA_MASK : ora #$E8 : sta !HDMA_MASK ; Act V: Ch 3 + Ch 5 + Ch 6 + Ch 7!
    rts
.lc_m3:
    lda !HDMA_MASK : ora #$E0 : sta !HDMA_MASK ; Act I: Ch 5 + Ch 6 + Ch 7 (Ch 3 = BG2VOFS!)
    rts

; ============================================================================
; WramSpawnLeadBurst: Emit lively 3-spark mint fountain per lead note-on!
; Spark slot (8 B): [+0=life_lo, +1=vx_s8], [+2=x_q8], [+4=y_q8], [+6=vy_q8]
; ============================================================================
WramSpawnLeadBurst:
    rep #$20
    lda.w #$D424 : jsr WramSpawnOneSpark ; far-left arc  (vx=-44, life=36)
    lda.w #$F42A : jsr WramSpawnOneSpark ; high-left arc (vx=-12, life=42)
    lda.w #$1428 : jsr WramSpawnOneSpark ; high-right    (vx=+20, life=40)
    lda.w #$3C24 : jsr WramSpawnOneSpark ; far-right arc (vx=+60, life=36)
    rts

WramSpawnLeadSpark:
    rep #$20
    lda !TEL_VBLANKS : and #$0010 : beq .sp_r
    lda.w #$E420 : bra .sp_go
.sp_r:
    lda.w #$2420
.sp_go:
WramSpawnOneSpark:
    ; A = (vx_s8 << 8) | life_u8
    phb
    pha
    sep #$20 : lda #$7E : pha : plb
    rep #$30
    ldx #$0000
.find_sp:
    lda.w !SPARKS_RAM,x : and #$00FF : beq .mk_sp
    txa : clc : adc.w #8 : tax
    cpx.w #96 : bne .find_sp
    pla : plb : rts
.mk_sp:
    pla : sta.w !SPARKS_RAM+0,x ; life (lo) + vx_s8 (hi)!
    lda !SPARK_MODE : cmp.w #2 : bne .sp_a0
    lda !SPC_LEAD_SEQ : clc : adc !TEL_VBLANKS : and #$0001 : beq .sp_a0
    lda !ANCHOR1_SX : xba : sta.w !SPARKS_RAM+2,x
    lda !ANCHOR1_SY : xba : sta.w !SPARKS_RAM+4,x
    bra .sp_vel
.sp_a0:
    lda !ANCHOR0_SX : xba : sta.w !SPARKS_RAM+2,x
    lda !ANCHOR0_SY : xba : sta.w !SPARKS_RAM+4,x
.sp_vel:
    ; Upward vy ∝ -(140 + pitch*8), with slight per-slot fan variation!
    txa : and #$0018 : asl a : asl a : clc : adc.w #$0110 : sta !NMI_T0
    lda !SPC_LEAD_PITCH : asl a : asl a : asl a : clc : adc !NMI_T0
    eor #$FFFF : inc a
    sta.w !SPARKS_RAM+6,x
    plb
    rts

; ============================================================================
; WramBuildOam: 60 Hz OAM Manager (Odometer, Sparks, Shadow, Scroller, Captions)
; ============================================================================
WramBuildOam:
    phb
    sep #$20 : lda #$7E : pha : plb
    rep #$30
    ldx #$0000
    lda #$F000
.clr_oam:
    sta.w !OAM_BUF,x
    inx : inx : inx : inx : cpx.w #512 : bne .clr_oam
    ldx #$0000 : lda #$0000
.clr_hi:
    sta.w !OAM_HI,x : inx : inx : cpx.w #32 : bne .clr_hi
    stz !OAM_IDX : stz !OAM_HI_IDX

    ; ---- 1. Update & Emit Mint Note Spark Fountains (8x8 OBJ Pal 4, tiles 196/197! Hidden during CRT beam!) ----
    lda !CRT_PHASE : beq + : jmp .sp_skip : +
    ldx #$0000
.sp_lp:
    lda.w !SPARKS_RAM,x : and #$00FF : bne + : jmp .sp_nxt : +
    dec a : sep #$20 : sta.w !SPARKS_RAM,x : rep #$20
    and #$00FF : bne + : jmp .sp_nxt : +
    ; Parabolic gravity (+$0012), OR gentle upward thermal draft (-$0004) for v12.4 Molten Foundry Embers (SPARK_MODE==4)!
    lda !SPARK_MODE : cmp.w #4 : beq .sp_ember_g
    lda.w !SPARKS_RAM+6,x : clc : adc.w #$0012 : bra .sp_gy
.sp_ember_g:
    lda.w !SPARKS_RAM+6,x : sec : sbc.w #$0004
.sp_gy:
    sta.w !SPARKS_RAM+6,x
    clc : adc.w !SPARKS_RAM+4,x : sta.w !SPARKS_RAM+4,x
    xba : and #$00FF : sta !NMI_T1 ; sy
    ; Signed horizontal velocity vx = sign_ext(hi byte of +0) << 2!
    lda.w !SPARKS_RAM+0,x : xba : and #$00FF : bit #$0080 : beq .svx_p : ora #$FF00
.svx_p:
    asl a : asl a : clc : adc.w !SPARKS_RAM+2,x : sta.w !SPARKS_RAM+2,x
    xba : and #$00FF : sta !NMI_T0 ; sx
    ; Skip off-screen & top-HUD sparks cleanly (y in [44..180]; SPARK_MODE==4 embers die cleanly before y < 52!)
    lda !NMI_T1 : cmp.w #182 : bcs .sp_nxt
    lda !SPARK_MODE : cmp.w #4 : bne .sp_y44
    lda !NMI_T1 : cmp.w #52 : bcc .sp_nxt
    lda.w !SPARKS_RAM,x : lsr a : lsr a : and #$0001 : clc : adc.w #$3CC4 ; OBJ Pal 6 Molten Copper-Gold Ember!
    bra .sp_emit
.sp_y44:
    lda !NMI_T1 : cmp.w #44 : bcc .sp_nxt
.sp_mint_t:
    lda.w !SPARKS_RAM,x : lsr a : lsr a : and #$0001 : clc : adc.w #$38C4
.sp_emit:
    phx : jsr WramEmit8x8 : plx
    lda !SPARK_MODE : cmp.w #3 : bne .sp_nxt
    lda.w #248 : sec : sbc !NMI_T0 : sta !NMI_T0
    lda.w #$38C4 : phx : jsr WramEmit8x8 : plx
    lda.w #216 : sec : sbc !NMI_T1 : sta !NMI_T1
    lda.w #$38C4 : phx : jsr WramEmit8x8 : plx
    lda.w #248 : sec : sbc !NMI_T0 : sta !NMI_T0
    lda.w #$38C4 : phx : jsr WramEmit8x8 : plx
.sp_nxt:
    txa : clc : adc.w #8 : tax : cpx.w #96 : beq + : jmp .sp_lp : +
.sp_skip:

    ; ---- 2. Translucent Bunny Drop Shadow (Act II: 32x16 at y=148 cleanly above chrome 1994!) ----
    lda !SHADOW_EN : beq .no_shd
    lda.w #112 : sta !NMI_T0
    lda.w #148 : sta !NMI_T1
    lda.w #$18C0 : jsr WramEmit16x16
    lda.w #128 : sta !NMI_T0
    lda.w #$18C2 : jsr WramEmit16x16
.no_shd:

    ; ---- 3. 32x32 Alive Waving Chrome Year Odometer (v12: ±2px per-digit 60 Hz sine wave + kick pulse!) ----
    lda !ODOM_EN : bne + : jmp .no_odom : +
    stz !NMI_T3              ; digit index 0..3
    lda.w #64 : sta !NMI_T2  ; x = 64, 96, 128, 160
.od_lp:
    ldx !NMI_T3
    lda !ODOM_EN : cmp.w #2 : bne .od_norm
    lda !TEL_VBLANKS : lsr a : clc : adc !NMI_T3 : and #$0007 : bra .od_tile
.od_norm:
    lda.w !ODOM_STATE,x : and #$000F
.od_tile:
    pha : lsr a : lsr a : asl a : asl a : asl a : asl a : asl a : asl a : sta !NMI_T0
    pla : and #$0003 : asl a : asl a : clc : adc !NMI_T0 : ora #$3A00 ; Pal 5, prio 3!
    pha
    ; Compute smooth per-digit vertical wave dy = SIN256[(TEL_VBLANKS*3 + d*48) & 255] >> 6 (-2..+2 px) + kick -1 px!
    lda !NMI_T3 : asl a : asl a : asl a : asl a : sta !NMI_T0 ; d*16
    asl a : clc : adc !NMI_T0                                 ; d*48
    clc : adc !TEL_VBLANKS : clc : adc !TEL_VBLANKS : clc : adc !TEL_VBLANKS
    and #$00FF : tax
    lda.w !SIN256_WRAM,x : and #$00FF : bit #$0080 : beq .od_sp : ora #$FF00
.od_sp:
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a ; -2..+1 px
    ldx !BEAT_VBL : cpx.w #4 : bcs .od_nk
    dec a                                                        ; subtle -1 px kick pop!
.od_nk:
    clc : adc.w #156 : sta !NMI_T1
    lda !NMI_T2 : sta !NMI_T0
    pla : pha : jsr WramEmit16x16
    lda !NMI_T2 : clc : adc.w #16 : sta !NMI_T0
    pla : pha : clc : adc.w #2 : jsr WramEmit16x16
    lda !NMI_T2 : sta !NMI_T0 : lda !NMI_T1 : clc : adc.w #16 : sta !NMI_T1
    pla : pha : clc : adc.w #32 : jsr WramEmit16x16
    lda !NMI_T2 : clc : adc.w #16 : sta !NMI_T0
    pla : clc : adc.w #34 : jsr WramEmit16x16
    lda !NMI_T2 : clc : adc.w #32 : sta !NMI_T2
    inc !NMI_T3 : lda !NMI_T3 : cmp.w #4 : bcs + : jmp .od_lp : +
.no_odom:

    ; ---- 4. 16x16 One-Shot Non-Wrapping Sine-Wave Greets Scroller (v12.10: 140-char chronological greets @ 5 px/VBl!) ----
    lda !SCROLL_EN : bne + : jmp .no_scr : +
    lda.w !SCROLL_STATE+0 : clc : adc.w #5 : sta.w !SCROLL_STATE+0
    cmp.w #16 : bcc .sc_no_adv
    sec : sbc.w #16 : sta.w !SCROLL_STATE+0
    lda.w !SCROLL_STATE+2 : inc a : sta.w !SCROLL_STATE+2
    cmp.w #140 : bcc .sc_no_adv
    stz !SCROLL_EN : jmp .no_scr
.sc_no_adv:
    stz !NMI_T3
.sc_lp:
    lda !NMI_T3 : asl a : asl a : asl a : asl a : clc : adc.w #8
    sec : sbc.w !SCROLL_STATE+0 : sta !NMI_T0
    lda !NMI_T3 : asl a : asl a : asl a : asl a
    clc : adc !TEL_VBLANKS : clc : adc !TEL_VBLANKS : clc : adc !TEL_VBLANKS : and #$00FF : tax
    lda.w !SIN256_WRAM,x : and #$00FF : bit #$0080 : beq .scp : ora #$FF00
.scp:
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a
    clc : adc.w #184 : sta !NMI_T1
    lda.w !SCROLL_STATE+2 : clc : adc !NMI_T3
    cmp.w #140 : bcs .sc_nxt         ; Non-wrapping: emit blank space after final "KEYGEN MUSICIANS *"!
    tax : lda.w !SCROLL_TEXT,x : and #$00FF
    cmp.w #36 : beq .sc_nxt
    pha : lsr a : lsr a : lsr a : asl a : asl a : asl a : asl a : asl a : sta !NMI_T2
    pla : and #$0007 : asl a : clc : adc !NMI_T2 : ora #$3C00 ; Pal 6, prio 3!
    jsr WramEmit16x16
.sc_nxt:
    inc !NMI_T3 : lda !NMI_T3 : cmp.w #15 : bcs + : jmp .sc_lp : +
.no_scr:

    ; ---- 5. v5 Clean Freeze-Beat Tracker Header ONLY (1..3 = WRITING BARS xx-yy @ y=138 cleanly above chrome year!) ----
    lda !CAPTION_ID : beq .no_cap
    cmp.w #4 : bcs .no_cap
    ldy.w #138 : ldx.w #$3E00 : jsr WramDrawCaption24
.no_cap:

    ; ---- 6. v5 Live 4-Channel ProTracker Tape (Top-Left active 2-row OR Freeze-Beat 3-row live MinGRU writer!) ----
    lda !VIS_MODE : bit #$0018 : beq .no_v5_trk
    jsl $7EA008              ; V5EmitTrackerOam (<= 12 OAM sprites/line, 100% live MinGRU notes/chords/drums!)
.no_v5_trk:

    ; ---- 7. v12.1 T-800 HUD Corner Brackets ONLY: Act III y=58..142, Act V b41 y=52..132 (clears EQ cleanly!) ----
    lda !HUD_EN : bne + : jmp .no_hud : +
    lda !BEAT_VBL : lsr a : lsr a : and #$0003 : sta !NMI_T2
    lda.w #74 : clc : adc !NMI_T2 : sta !NMI_T0
    lda !ODOM_EN : beq .hud_a5_top
    lda.w #58 : bra .hud_y0
.hud_a5_top:
    lda.w #52
.hud_y0:
    clc : adc !NMI_T2 : sta !NMI_T1
    lda.w #$3CFE : jsr WramEmit8x8 ; Top-Left ┌
    lda.w #174 : sec : sbc !NMI_T2 : sta !NMI_T0
    lda.w #$7CFE : jsr WramEmit8x8 ; Top-Right ┐ (H-flip)
    lda !ODOM_EN : beq .hud_a5_bot
    lda.w #142 : bra .hud_y1
.hud_a5_bot:
    lda.w #132
.hud_y1:
    sec : sbc !NMI_T2 : sta !NMI_T1
    lda.w #$FCFE : jsr WramEmit8x8 ; Bottom-Right ┘ (HV-flip)
    lda.w #74 : clc : adc !NMI_T2 : sta !NMI_T0
    lda.w #$BCFE : jsr WramEmit8x8 ; Bottom-Left └ (V-flip)
.no_hud:
    plb
    rts

; Helper: WramDrawCaption24(A=cap_id 1..13, Y=screen_y, X=tile_attr_hi $3E00) — 18-char centered @ x=56!
WramDrawCaption24:
    rep #$30
    stx !NMI_T2              ; attr mask
    sty !NMI_T1              ; screen Y
    ; offset = (id - 1) * 18 = (id - 1) * 16 + (id - 1) * 2
    dec a : asl a : sta !NMI_T0 : asl a : asl a : asl a : clc : adc !NMI_T0 : tax
    lda.w #56 : sta !NMI_T0  ; centered 18-char field (144 px) starts at x = 56!
    lda.w #18 : sta !NMI_T3
.dc_lp:
    lda.w !CAP_STR_BUF,x : and #$00FF
    beq .dc_sp
    ora !NMI_T2
    phx : jsr WramEmit8x8 : plx
.dc_sp:
    lda !NMI_T0 : clc : adc.w #8 : sta !NMI_T0
    inx : dec !NMI_T3 : bne .dc_lp
    rts

EqBarXLut:
    db 10, 20, 30, 40, 208, 218, 228, 238

; ---- OAM Helpers ----
WramEmit16x16:
    rep #$30
    ldx !OAM_IDX : cpx.w #512 : bcs .e16_done
    sta.w !OAM_BUF+2,x
    sep #$20
    lda !NMI_T0 : sta.w !OAM_BUF+0,x
    lda !NMI_T1 : sta.w !OAM_BUF+1,x
    rep #$20
    lda !OAM_HI_IDX : lsr a : lsr a : tay
    lda !OAM_HI_IDX : and #$0003
    sep #$20
    beq .s0 : cmp #$01 : beq .s1 : cmp #$02 : beq .s2
    lda #$80 : bra .ss
.s0: lda #$02 : bra .ss
.s1: lda #$08 : bra .ss
.s2: lda #$20
.ss:
    ora.w !OAM_HI,y : sta.w !OAM_HI,y
    rep #$20
    lda !OAM_IDX : clc : adc.w #4 : sta !OAM_IDX
    inc !OAM_HI_IDX
.e16_done:
    rts

WramEmit8x8:
    rep #$30
    ldx !OAM_IDX : cpx.w #512 : bcs .e8_done
    sta.w !OAM_BUF+2,x
    sep #$20
    lda !NMI_T0 : sta.w !OAM_BUF+0,x
    lda !NMI_T1 : sta.w !OAM_BUF+1,x
    rep #$20
    lda !OAM_IDX : clc : adc.w #4 : sta !OAM_IDX
    inc !OAM_HI_IDX
.e8_done:
    rts

; ---- WramDmaOneCol: Stream ONE column from WRAM $7F:!DMA_WRAM_PTR -> VRAM (re-entrancy safe!) ----
WramDmaOneCol:
    rep #$20
    lda !DMA_COL_CUR : xba : asl a
    clc : adc !DMA_VRAM_ROW : sta $2116
    lda #$1801 : sta $4300
    lda !DMA_WRAM_PTR : sta $4302
    lda !DMA_COL_B : sta $4305
    sep #$20 : lda #$80 : sta $2115 : lda #$7F : sta $4304 : lda #$01 : sta $420B
    rep #$20
    lda !DMA_WRAM_PTR : clc : adc !DMA_COL_B : sta !DMA_WRAM_PTR
    inc !DMA_COL_CUR
    rts

; ---- WramRunGsu: Arm pending FB DMA, launch GSU-2 (RON=1, RAN=1), wait STOP! ----
WramRunGsu:
    rep #$20
    lda !DMA_PENDING : beq .go_gsu
    lda !DMA_ACTIVE : bne .go_gsu
    stz !DMA_PENDING
    stz !DMA_WRAM_PTR
    lda !DMA_MINTX : sta !DMA_COL_CUR
    lda !DMA_NCOLS : sta !DMA_C1
    lda #$0001 : sta !DMA_ACTIVE
.go_gsu:
    lda #$0001 : sta !TEL_GSU_BUSY
    sep #$20
    lda #$1B : sta $303A     ; SCMR: RON=1, RAN=1, HT=00 (128px), MD=11 (8bpp)
    lda #$01 : sta $3034     ; PBR = $01
    rep #$20
    lda #$8000 : sta $301E   ; R15 = $8000 -> GSU GO!
.wt_gsu:
    sep #$20
    lda $3030 : and #$20 : bne .wt_gsu
    lda #$03 : sta $303A     ; RON=0, RAN=0 (return bus to 65C816!)
    rep #$20
    stz !TEL_GSU_BUSY
    rts

; ---- WramSpcSendCmd(8-bit A = cmd_id, $2141..$2143 already loaded!) ----
WramSpcSendCmd:
    sep #$20
    pha
    lda !IPC_SEQ : inc a : and #$0F : sta !IPC_SEQ
    asl a : asl a : asl a : asl a
    ora 1,s
    sta $2140
    pla
.wt_ack:
    lda $2140 : lsr a : lsr a : lsr a : lsr a
    cmp !IPC_SEQ : bne .wt_ack
    rts

assert pc() <= $1DC0, "WRAM engine exceeded $0200..$1DC0!"
base off
WramCodeEnd:
