; ============================================================================
; WRONG DECADE v9 — 65C816 Master (bar, row) Timeline Sequencer (44.5 Bars = 71.20s)
; Double-Reveal Masterpiece:
;   Reveal #1 (b2..b7):  Flat 2D Orthographic Teapot -> Optical Hitchcock/Vertigo Dolly Zoom
;                        (V_PERSP_K $0300 -> $7600, 1.03x -> 3.24x!) -> Liquid Chrome -> WRONG DECADE DROP!
;   Reveal #2 (b23..34): Velvet Twist Break -> "oh, by the way..." -> 60 FPS Staggered Line-by-Line
;                        Fade-In ("what you're hearing" / "is being generated in real time" /
;                        "by a neural network") -> Live MinGRU Internals (h1 + Piano Roll + Softmax!) ->
;                        0.8s Dead Silence -> 3DGS "OH SHIT" -> Seamless LSD Meltdown!
; ============================================================================
; Keyed STRICTLY to !SPC_BAR (1..45, $FF=done) and !SPC_ROW (0..15)!
; ============================================================================

UpdateTimeline:
    rep #$30
    lda #$4000 : sta !PERSP_K       ; Safe default 1.00x normal optical lens for every act!
    stz !BOOKEND_SPARK              ; Default OFF; enabled ONLY for CRT Power-On (b1) & CRT Power-Off (b44..45)!
    lda !SPC_BAR
    cmp #$00FF : bne .not_done
    ; Song finished -> pure black fade hold
    stz !MASTER_BRIGHT : stz !BG0_MODE : stz !BG2_MODE : stz !ODOM_EN
    stz !CAPTION_ID : stz !SCROLL_EN : stz !SPARK_MODE : stz !SHADOW_EN
    rts
.not_done:
    cmp.w #1  : bne + : jmp Act0_Decrunch : +
    cmp.w #2  : bne + : jmp Act0_Fission : +
    cmp.w #7  : bcc .go_dolly       ; b3..6:   Act I-A REVEAL #1: Flat 2D -> Optical Vertigo Dolly Zoom (4 bars)
    cmp.w #15 : bcc .go_act1        ; b7..14:  Act I-B WRONG DECADE + 1975 Utah Teapot Drop & Hook A (8 bars)
    cmp.w #19 : bcc .go_act2        ; b15..18: Act II  1994 Stanford Bunny (4 bars, Freeze #1 ELIMINATED!)
    cmp.w #23 : bcc .go_act3        ; b19..22: Act III 2029 T-800 (4 bars, immediate Am->Dm shift!)
    cmp.w #30 : bcc .go_twist       ; b23..29: Act IV-A REVEAL #2: Staggered Twist + Live MinGRU Internals + 0.8s Silence!
    cmp.w #39 : bcc .go_act4        ; b30..38: Act IV-B OH SHIT -> LSD Meltdown (b30-34) + 1993<->2026 (b35-38)!
    cmp.w #44 : bcc .go_act5        ; b39..43: Act V   Full-Size Hero Encore Carousel (5 bars, 100% GSU OUTRO!)
    beq .go_crt                     ; b44:     CRT-Off Vortex Implosion
    jmp Act5_Tail                   ; b45:     Single-Splat Bookend -> #000000 at 71.20s!

.go_dolly: jmp Act1_DollyIntro
.go_act1:  jmp Act1_Teapot
.go_act2:  jmp Act2_Bunny
.go_act3:  jmp Act3_Dragon
.go_twist: jmp Act4A_Twist
.go_act4:  jmp Act4_BigBang
.go_act5:  jmp Act5_Family
.go_crt:   jmp Act5_CrtOff

; ============================================================================
; ACT 0 · Bar 1 PURE CRT POWER-ON -> DECRUNCH (0:00.0 - 0:01.6) — v12.2 ZERO GREY BLOB!
;   b1 r0     (t=0..5):   Crisp pure #FFFFFF 2x2 phosphor pinpoint on #000000 black
;   b1 r1..r3 (t=6..19):  2-px blazing #FFFFFF horizontal CRT beam expands 2px -> 256px
;   b1 r3..r5 (t=20..35): Vertical CRT aperture expands 2px -> 192px into copper/steel decrunch
;   b1 r6..15 (t=36..95): Clean 1993 copper/steel decrunch stripes (ZERO dot/grey blob in center!)
; ============================================================================
Act0_Decrunch:
    lda #$0000 : sta !TEL_ACT
    lda #$0001 : sta !COMP_WIN
    lda #$0001 : sta !FROZEN_BG1
    stz !BG2_MODE : stz !BG1_FX_MODE : stz !LASER_EN : stz !BOOKEND_SPARK
    stz !ODOM_EN : stz !SCROLL_EN : stz !SHADOW_EN : stz !SPARK_MODE : stz !SHADER_EN
    stz !WANT_KALEIDO : stz !MOSAIC_LVL : stz !EQ_EN : stz !HUD_EN
    stz !CAPTION_ID : stz !VIS_MODE : stz !MELT_AMP
    lda.w #15 : sta !MASTER_BRIGHT
    lda.w #7 : sta !TEL_VFX_MODE
    lda.w #1 : sta !ACT_NSPLATS
    lda.w #1 : sta !TEL_GRID_VBL
    stz !ACT_RMODE : stz !ACT_FLAGS
    lda !LAST_SCENE_SW : cmp.w #$0100 : bcs .a0_inited
    lda.w #$0100 : sta !LAST_SCENE_SW
    jsr LoadTeapotPaletteStatic
    jsr LoadWinampBg2Pal
.a0_inited:
    lda !SPC_ROW : asl a : sta !TMP0 : asl a : clc : adc !TMP0
    clc : adc !VBL_SUB : sta !TMP0
    cmp.w #6  : bcc .a0_pinpoint
    cmp.w #20 : bcc .a0_h_expand
    cmp.w #36 : bcc .a0_v_expand
    cmp.w #72 : bcc .a0_decrunch
    ; t = 72..95 (b1 r12..r15, 0.40s): Copper/steel decrunch stripes collapse cleanly to PURE PITCH BLACK by b2 r0!
    stz !CRT_PHASE
    lda.w #4 : sta !BG0_MODE
    lda !TMP0 : sec : sbc.w #72 : asl a : sta !TMP1 : asl a : clc : adc !TMP1 : sta !H_COLLAPSE ; 0..138 -> collapses past 128!
    lda #$0001 : sta !H_DIRTY
    rts
.a0_decrunch:
    ; t = 36..71 (b1 r6..r11): Clean 192-line copper/steel decrunch stripes (ZERO center dot!)
    stz !CRT_PHASE
    lda.w #1 : sta !BG0_MODE
    rts
.a0_pinpoint:
    ; t = 0..5: Crisp pure #FFFFFF 2x2 phosphor pinpoint via Color Window (NO grey tile 253!)
    lda.w #161 : sta !CRT_PHASE
    lda.w #5 : sta !BG0_MODE
    rts
.a0_h_expand:
    ; t = 6..19: Blazing #FFFFFF 2-line horizontal beam expands 2px -> 256px!
    sec : sbc.w #6 : sta !TMP1
    asl a : asl a : clc : adc !TMP1 : sta !TMP1 ; (t-6)*5 (0..65)
    lda.w #161 : sec : sbc !TMP1
    cmp.w #97 : bcs .a0_he_ok : lda.w #97
.a0_he_ok:
    sta !CRT_PHASE
    lda.w #5 : sta !BG0_MODE
    rts
.a0_v_expand:
    ; t = 20..35: Vertical aperture opens 2px -> 192px into decrunch stripes!
    sec : sbc.w #20 : sta !TMP1
    asl a : sta !TMP2 : asl a : clc : adc !TMP2 : sta !TMP2
    lda.w #96 : sec : sbc !TMP2 : sta !CRT_PHASE
    lda.w #1 : sta !BG0_MODE
    lda !TMP1 : bne .a0_ve_ret
    lda.w #14 : sta !FLASH_LEVEL
.a0_ve_ret:
    rts

; ============================================================================
; ACT 0 · Bar 2 STUDIO-SPOTLIGHT REVEAL FROM TOTAL DARKNESS (0:01.6 - 0:03.2) — v12.2!
;   Screen is 100% pure pitch-black #000000 (BG0_MODE = 6); a 60 FPS directional
;   studio spotlight progressively illuminates the 2D cel-shaded Utah Teapot from
;   upper-left white specular crescent & copper knob top -> sunlit face -> full form!
; ============================================================================
Act0_Fission:
    lda #$0000 : sta !TEL_ACT
    lda #$0002 : sta !COMP_WIN       ; W2 slack composes LEAD_A b2-3!
    lda #$0001 : sta !FROZEN_BG1     ; BG1 hidden (BG2_MODE=6 -> $212C=$12!)
    stz !CAPTION_ID : stz !HUD_EN : stz !EQ_EN : stz !VIS_MODE : stz !SHADER_EN : stz !LASER_EN
    stz !MELT_AMP : stz !MOSAIC_LVL : stz !CRT_PHASE
    lda.w #6 : sta !BG0_MODE         ; Pure pitch-black #000000 studio backdrop!
    lda.w #6 : sta !BG2_MODE         ; 16-bit 2D pixel-art Teapot on BG2!
    lda.w #15 : sta !MASTER_BRIGHT

    lda !LAST_SCENE_SW : cmp.w #$0200 : bcs .f_lit
    lda.w #$0200 : sta !LAST_SCENE_SW
    lda #$0001 : sta !H_DIRTY
    jsr ForceFullBg1Clear
    jsr LoadTeapotGbufSetup
    jsr LoadTeapot2dCard             ; Starts CGRAM 1..15 at #000000 (100% invisible in darkness!)
.f_lit:
    lda !SWAP_ACTIVE : bne .f_ret
    ; t = row*6 + VBL_SUB (0..95 across Bar 2 -> Stages 1..4: specular rim -> upper face -> mid body -> underside!)
    lda !SPC_ROW : asl a : sta !TMP0 : asl a : clc : adc !TMP0 : clc : adc !VBL_SUB
    jsr UpdateTeapot2dSpotlight
.f_ret:
    rts

; ============================================================================
; ACT I-A · Bars 3..6 REVEAL #1: 16-BIT 2D TEAPOT -> CYAN LASER PEEL -> 3D SWOOP!
;   b3:    Crisp 16-bit 2D pixel-art Teapot still on black (b3 r12..15 pre-renders chrome 3DGS behind BG2!)
;   b4:    Electric Cyan 3D-Scanner Laser sweeps top->bottom (y=66..158), peeling 2D pixel-art (BG2 below)
;          into gleaming 60 Hz liquid-chrome 3D Gaussian Splats (BG1 above) to the exact single scanline!
;   b5..6: DRAMATIC 3D CAMERA FLY-AROUND SWOOP: overhead dive (pitch 0->-40, looking INTO 3D circular lid!)
;          -> low close-up swoop right under the gleaming chrome spout (CAM_DIST 18000->12800!) + copper sky
;          -> b6 r12..15 360-deg whip-snap -> COLOSSAL b7.0 WRONG DECADE + 1975 DROP!
; ============================================================================
Act1_DollyIntro:
    lda #$0001 : sta !TEL_ACT
    stz !COMP_WIN : stz !MOSAIC_LVL : stz !HUD_EN : stz !EQ_EN
    stz !CAPTION_ID : stz !ODOM_EN : stz !VIS_MODE : stz !SPARK_MODE
    stz !ACT_RMODE : stz !ACT_VFX_AMP : stz !ACT_VFX_PH : stz !BG1_FX_MODE : stz !ACT_POS_SCALE
    lda.w #1 : sta !TEL_VFX_MODE     ; v12.6: 144-color smooth GsuRelightToVfx (ZERO 16-bin Trick B banding!)
    lda.w #!SC_TEAPOT : sta !TEL_SCENE_ID
    lda.w #1024 : sta !ACT_NSPLATS   ; Full 1,024 back-face-culled + 0.56*r soft-halo stamps!
    lda.w #4 : sta !TEL_GRID_VBL
    lda.w #$8011 : sta !ACT_RAD_SCALE
    lda #$000A : sta !ACT_FLAGS      ; Back-Face Cull(2) + RadScale(8) (NO GBuf bit 0!)
    lda.w #15 : sta !MASTER_BRIGHT

    lda !SPC_BAR
    cmp.w #3 : beq .dz_b3_flat
    cmp.w #4 : beq .dz_b4_laser
    jmp .dz_b56_orbit

.dz_b3_flat:
    ; ---- Bar 3 (0:03.2 - 0:04.8): FINISH STUDIO-SPOTLIGHT REVEAL (r0..r6) -> POISED HOLD -> PRE-RENDER 3DGS! ----
    stz !LASER_EN : stz !CAM_YAW : stz !CAM_PITCH : stz !BG1_SCR_X : stz !BG1_SCR_Y : stz !TEL_VFX_MODE
    lda.w #6 : sta !BG0_MODE         ; Pure pitch-black #000000 studio backdrop!
    lda.w #6 : sta !BG2_MODE         ; BG2 2D pixel-art ONLY ($212C=$12 hides BG1!)
    lda.w #18000 : sta !CAM_DIST     ; Pixel-for-pixel aligned with bg2_teapot2d!
    lda.w #6 : sta !SHADER_EN        ; v12.6: Zero-bleed 144-color Cel-2D -> Smooth Chrome crossfader at LSD_PAL_T = 0!
    stz !LSD_PAL_T
    ; b3 r0..r6 (t = 96 + row*6 + VBL_SUB = 96..137): fade in underside + dark cel outline to 100%!
    lda !SPC_ROW : cmp.w #7 : bcs .b3_lit_ok
    asl a : sta !TMP0 : asl a : clc : adc !TMP0 : clc : adc !VBL_SUB : clc : adc.w #96
    jsr UpdateTeapot2dSpotlight
    lda #$0001 : sta !FROZEN_BG1
    rts
.b3_lit_ok:
    ; Lock 100% lit cel-shaded palette once at b3 r7, hold poised in pitch black through r11!
    lda !LAST_SCENE_SW : cmp.w #$0307 : bcs .b3_chk_pre
    lda.w #$0307 : sta !LAST_SCENE_SW
    lda.w #140 : jsr UpdateTeapot2dSpotlight
.b3_chk_pre:
    lda !SPC_ROW : cmp.w #12 : bcs .b3_pre
    lda #$0001 : sta !FROZEN_BG1
    rts
.b3_pre:
    ; Pre-render Col B Cel-Shaded 1,024-splat 3DGS behind BG2 during b3 r12..r15!
    lda !LAST_SCENE_SW : cmp.w #$030C : bcs .b3_pre2
    lda.w #$030C : sta !LAST_SCENE_SW
    jsr LoadTeapotCel2dPal
.b3_pre2:
    stz !FROZEN_BG1
    rts

.dz_b4_laser:
    ; ---- Bar 4 (0:04.8 - 0:06.4): MOTIONLESS CYAN LASER PEEL -> EXACT CEL-SHADED 1,024-SPLAT 3DGS! ----
    stz !FROZEN_BG1 : stz !CAM_YAW : stz !CAM_PITCH : stz !BG1_SCR_X : stz !BG1_SCR_Y : stz !TEL_VFX_MODE
    lda.w #6 : sta !BG0_MODE         ; Keep pure #000000 black seamless from b2..b3!
    lda.w #6 : sta !BG2_MODE         ; Keep BG2 2D pixel-art staged below laser!
    lda.w #2 : sta !LASER_EN         ; Electric Cyan Laser + Ch 4 ($212C) 1-scanline BG1/BG2 split!
    lda.w #6 : sta !SHADER_EN        ; Keep exact cel-shaded 144-color teapot_cel2d_pal.bin (LSD_PAL_T = 0) behind beam!
    stz !LSD_PAL_T
    stz !ACT_VFX_PH                  ; Motionless studio lighting during 2D->3D Cyan Laser Peel!
    lda.w #18000 : sta !CAM_DIST     ; Pixel-for-pixel locked to bg2_teapot2d (ZERO bounce!)
    lda !LAST_SCENE_SW : cmp.w #$0400 : bcs .b4_ls
    lda.w #$0400 : sta !LAST_SCENE_SW
    lda.w #64 : sta !LASER_SY : sta !LASER_TARGET_Y
.b4_ls:
    ; Smooth 60 FPS sweep from y=64 -> y=160 across 96 VBlanks (1 scanline/VBlank!)
    lda !SPC_ROW : asl a : sta !TMP0 : asl a : clc : adc !TMP0 ; row * 6
    clc : adc !VBL_SUB : clc : adc.w #64 : sta !LASER_TARGET_Y
    rts

.dz_b56_orbit:
    ; ---- Bars 5..6 (0:06.4 - 0:09.6): 1,024-SPLAT MONOTONIC 360-DEG ORBIT + SUNSET-SYNCED CEL->144-COLOR CHROME! ----
    stz !BG2_MODE : stz !LASER_EN : stz !FROZEN_BG1 : stz !BG1_SCR_X : stz !BG1_SCR_Y
    lda.w #1024 : sta !ACT_NSPLATS
    lda.w #$8011 : sta !ACT_RAD_SCALE
    lda !SPC_BAR : cmp.w #6 : beq .o_sky
    ; Bar 5 (0:06.4-0:08.0): Keep crisp cel porcelain on pure #000000 black; subtle 25% sheen ONLY on r12..15!
    lda.w #6 : sta !BG0_MODE
    lda.w #6 : sta !SHADER_EN
    lda !SPC_ROW : cmp.w #12 : bcs .o_b5_hint
    stz !LSD_PAL_T : bra .o_sky_ok
.o_b5_hint:
    lda.w #1 : sta !LSD_PAL_T : bra .o_sky_ok
.o_sky:
    ; Bar 6 (0:08.0-0:09.6): Copper twilight sunset rises -> 144-color smooth chrome/copper ignites IN LOCKSTEP (r0..5 -> 100%)!
    lda.w #2 : sta !BG0_MODE
    lda !SPC_ROW : cmp.w #6 : bcs .o_b6_full
    lda.w #6 : sta !SHADER_EN
    lsr a : clc : adc.w #2 : cmp.w #4 : bcc .o_b6_t : lda.w #4
.o_b6_t:
    sta !LSD_PAL_T : bra .o_sky_ok
.o_b6_full:
    stz !SHADER_EN                   ; Full 100% static 144-color teapot_pal.bin (ZERO 16-bin Trick B!)
    lda.w #4 : sta !LSD_PAL_T
    lda !LAST_SCENE_SW : cmp.w #$0606 : bcs .o_sky_ok
    lda.w #$0606 : sta !LAST_SCENE_SW
    jsr LoadTeapotPaletteStatic
.o_sky_ok:
    ; u = (bar - 5)*16 + row (0..31)
    lda !SPC_BAR : sec : sbc.w #5 : asl a : asl a : asl a : asl a
    clc : adc !SPC_ROW : sta !TMP0   ; TMP0 = u (0..31)
    ; yaw = (u*8 + VBL_SUB + (VBL_SUB>>1)) & 255 (exact smooth 0..255 across 192 VBlanks!)
    asl a : asl a : asl a : clc : adc !VBL_SUB : sta !TMP1
    lda !VBL_SUB : lsr a : clc : adc !TMP1 : and #$00FF : sta !CAM_YAW
    ; half-sine s = SIN256[yaw >> 1] (0..127..0 smooth arch!)
    lsr a : tax
    lda.l $7E0000+!SIN256_WRAM,x : and #$007F : sta !TMP2 ; s = 0..127
    ; pitch = -(s >> 3) (0 -> -15 = -21 deg: shows 3D circular lid while keeping spout+handle 100% unmistakable!)
    lsr a : lsr a : lsr a : eor #$FFFF : inc a : sta !CAM_PITCH
    ; CAM_DIST = (18000 - u*16) - s*26 (18000 -> 14442 -> 17504!)
    lda !TMP0 : asl a : asl a : asl a : asl a : sta !TMP1 ; u*16
    lda.w #18000 : sec : sbc !TMP1 : sta !TMP1            ; base = 18000 - u*16
    lda !TMP2 : asl a : sta !TMP3                         ; s*2
    asl a : asl a : clc : adc !TMP3 : sta !TMP3           ; s*10
    lda !TMP2 : asl a : asl a : asl a : asl a : clc : adc !TMP3 ; s*16 + s*10 = s*26!
    sta !TMP3
    lda !TMP1 : sec : sbc !TMP3 : sta !CAM_DIST
    lda !TEL_VBLANKS : asl a : clc : adc !CAM_YAW : and #$00FF : sta !ACT_VFX_PH
    rts

; ============================================================================
; ACT I-B · Bars 7..14 "WRONG DECADE" + "1975" Utah Teapot (0:09.6 - 0:22.4)
; ============================================================================
Act1_Teapot:
    lda #$0001 : sta !TEL_ACT
    stz !COMP_WIN : stz !FROZEN_BG1 : stz !MOSAIC_LVL : stz !HUD_EN : stz !EQ_EN : stz !CAPTION_ID
    lda.w #15 : sta !MASTER_BRIGHT
    lda.w #4 : sta !TEL_GRID_VBL     ; 15 FPS on 4-VBl beat grid!
    lda.w #!SC_TEAPOT : sta !TEL_SCENE_ID
    lda.w #1024 : sta !ACT_NSPLATS   ; Full 1,024 back-face-culled + 0.56*r soft-halo splats!
    stz !ACT_RMODE : stz !ACT_POS_SCALE
    lda.w #2 : sta !BG0_MODE         ; Copper sky gradient!
    stz !SHADER_EN                   ; v12.6: Pure 144-color smooth metallic teapot_pal.bin (NO 16-bin Trick B!)

    ; One-shot COLOSSAL DROP at Bar 7.0: white flash + WRONG DECADE logo + wireframe mountains + odometer 1975!
    lda !LAST_SCENE_SW : cmp.w #$0700 : bcs .a1_inited
    lda.w #$0700 : sta !LAST_SCENE_SW
    lda.w #31 : sta !FLASH_LEVEL     ; 6-frame full-screen white fixed-color add!
    lda #$0001 : sta !BG2_MODE       ; WRONG DECADE logo + copper-through-logo + scrolling mountains!
    lda #$0001 : sta !ODOM_EN
    jsr SetOdom1975
    jsr LoadAct1SkyAndLogo
    jsr LoadTeapotPaletteStatic
    stz !ACT_ANC_EN
.a1_inited:
    lda !SPC_KICK_ENVX : lsr a : lsr a : lsr a : lsr a : lsr a : lsr a
    clc : adc.w #$8010 : sta !ACT_RAD_SCALE
    lda #$000A : sta !ACT_FLAGS      ; Back-Face Cull(2) + RadScale(8) (144-color GsuRelightToVfx, NO GBuf!)
    lda !SPC_KICK_ENVX : asl a : asl a : asl a : asl a : sta !TMP0
    lda.w #19456 : sec : sbc !TMP0 : sta !CAM_DIST

    ; Dynamic Continuous Orbit across bars 7..14 (v12.9 Fix #2: 100% C1-continuous across b10 -> b11!)
    lda !SPC_BAR : sec : sbc.w #7
    asl a : asl a : asl a : asl a : asl a : asl a ; (bar-7)*64
    sta !TMP0
    lda !SPC_ROW : asl a : asl a : clc : adc !TMP0 : sta !TMP0
    lda !VBL_SUB : lsr a : clc : adc !TMP0 : and #$00FF
    sta !CAM_YAW

    ; Bars 7..10: Logo + Pouet Animated Wireframe Mountains + Bottom 32-Band Winamp framing chrome 1975!
    lda !SPC_BAR : cmp.w #11 : bcc + : jmp .a1_hook : +
    lda.w #$0001 : sta !VIS_MODE
    lda !SPC_BAR : cmp.w #9 : bcs .a1_wave
    lda !SPC_BAR : cmp.w #7 : bne .a1_l0
    lda !SPC_ROW : cmp.w #2 : bcs .a1_l0
    lda.w #8 : sec : sbc !VBL_SUB : bpl .a1_ls : lda #$0000
.a1_ls: sta !BG2_SCR_Y : bra .a1_p1
.a1_l0:
    stz !BG2_SCR_Y
.a1_wave:
.a1_p1:
    ; v12: Keep Teapot pitch cleanly in -11..+11 deg so spout+handle+lid ALWAYS read unmistakably!
    lda !TEL_VBLANKS : asl a : and #$00FF : tax
    lda.l $7E0000+!SIN256_WRAM,x : and #$00FF : bit #$0080 : beq .p1p : ora #$FF00
.p1p:
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a
    ; Smoothly settle pitch -> 0 across b10 r12..r15 so b11 r0 starts seamlessly from pitch=0!
    ldx !SPC_BAR : cpx.w #10 : bne .p1_st
    ldx !SPC_ROW : cpx.w #12 : bcc .p1_st
    cmp #$8000 : ror a
.p1_st:
    sta !CAM_PITCH
    lda.w #1 : sta !TEL_VFX_MODE     ; v12.6: Smooth 144-color GsuRelightToVfx orbiting specular highlight!
    lda !TEL_VBLANKS : asl a : clc : adc !CAM_YAW : and #$00FF : sta !ACT_VFX_PH
    stz !SPARK_MODE : stz !ACT_VFX_AMP
    stz !BG1_FX_MODE
    rts

.a1_hook:
    ; Bars 11..14: HOOK A enters! 3-band stars + Winamp + Centered Scope (v12.9 Fix #2: ZERO 1-frame snap!)
    lda.w #$0005 : sta !VIS_MODE
    stz !SPARK_MODE
    lda.w #512 : sta !ACT_NSPLATS    ; Twist/Wobble VFX fast 512-prefix
    lda #$0008 : sta !ACT_FLAGS      ; v12.6: RadScale(8) ONLY (NO GBuf bit 0 -> preserves 144-color teapot_pal + 3D AO!)
    stz !ACT_POS_SCALE
    lda !LAST_SCENE_SW : cmp.w #$0B00 : bcs .a1_h_ok
    lda.w #$0B00 : sta !LAST_SCENE_SW
    lda.w #31 : sta !FLASH_LEVEL     ; v12.9 Fix #2: Full-screen beat-locked white flash masks 2-VBl stars tile+map swap!
    lda.w #2 : sta !BG2_MODE         ; 3-band parallax starfield!
    jsr UploadBg2StarsMap
.a1_h_ok:
    stz !BG1_FX_MODE
    lda !SPC_BAR : cmp.w #13 : bcs .a1_wob
    ; Bars 11..12: Helical TWIST with smooth ease-in across b11 r0..r7 (pitch 0 -> -10, twist 0 -> full)!
    lda.w #2 : sta !TEL_VFX_MODE
    stz !ACT_VFX_PH
    lda !SPC_LEAD_PITCH : asl a : asl a : asl a : asl a : clc : adc.w #280 : sta !TMP1
    lda !SPC_BAR : cmp.w #11 : bne .a1_tw_full
    lda !SPC_ROW : cmp.w #8 : bcs .a1_tw_full
    ; Ramp CAM_PITCH smoothly 0 -> -9 across b11 r0..r7!
    sta !TMP0 : lsr a : lsr a : clc : adc !TMP0 : eor #$FFFF : inc a : sta !CAM_PITCH
    ; Ramp twist amp smoothly 0 -> 25% -> 50% -> 75% across b11 r0..r7!
    lda !SPC_ROW : cmp.w #2 : bcc .tw_z
    cmp.w #4 : bcc .tw_q
    cmp.w #6 : bcc .tw_h
    lda !TMP1 : lsr a : sta !TMP0 : lsr a : clc : adc !TMP0 : sta !ACT_VFX_AMP : rts
.tw_z: stz !ACT_VFX_AMP : rts
.tw_q: lda !TMP1 : lsr a : lsr a : sta !ACT_VFX_AMP : rts
.tw_h: lda !TMP1 : lsr a : sta !ACT_VFX_AMP : rts
.a1_tw_full:
    lda !TMP1 : sta !ACT_VFX_AMP
    lda.w #$FFF6 : sta !CAM_PITCH    ; -10 = -14 deg (spout + handle + lid crystal-clear!)
    rts

.a1_wob:
    ; Bars 13..14: WOBBLE jelly on snare (clean +10 deg pitch — never an unrecognizable ball!)
    lda.w #7 : sta !CAM_PITCH        ; +7 = +10 deg!
    lda !SPC_SNARE_HIT : bne .a1_do_wob
    lda !SHADER_SPEC : bne .a1_do_wob
    lda.w #1 : sta !TEL_VFX_MODE     ; v12.6: Smooth 144-color GsuRelightToVfx between snare wobbles!
    lda !TEL_VBLANKS : asl a : clc : adc !CAM_YAW : and #$00FF : sta !ACT_VFX_PH
    stz !ACT_VFX_AMP : bra .a1_chk_whip
.a1_do_wob:
    lda.w #3 : sta !TEL_VFX_MODE
    lda !TEL_VBLANKS : asl a : asl a : and #$00FF : sta !ACT_VFX_PH
.a1_chk_whip:
    ; v12.1: Keep smooth natural Teapot orbit straight into b15.0 (ZERO snap-back to yaw=0!)
    stz !BG1_FX_MODE
    rts

; ============================================================================
; ACT II · Bars 15..18 "1994" Smooth 144-Color Iridescent Pearl-Chrome Stanford Bunny!
;   b15 r0..r7  (0:22.4-0:23.2, 0.8s): 1-to-1 3DGS Morph Teapot -> Bunny + RGB555 crossfade (ZERO blank gap!)
;   b15 r8..b17 r3 (0:23.2-0:26.0, 2.8s): PURE HERO SHOWCASE — 768-culled 144-color + 3D AO, starting ICONIC FRONT (yaw=32), ZERO waving!
;   b17 r4..b18 r15 (0:26.0-0:28.8, 2.8s): Smooth ease-in musical liquid wave synced to 1994 groove -> seamless b19 Bunny->Molten T-800!
; ============================================================================
Act2_Bunny:
    lda #$0002 : sta !TEL_ACT
    stz !COMP_WIN : stz !FROZEN_BG1 : stz !MOSAIC_LVL : stz !HUD_EN : stz !EQ_EN : stz !CAPTION_ID
    stz !BG1_FX_MODE : stz !BG2_SCR_Y : stz !SPARK_MODE : stz !ACT_RMODE
    lda.w #$0005 : sta !VIS_MODE     ; Zero-Spoiler: Winamp + Connected Scope ONLY (NO Piano Roll!)
    lda.w #15 : sta !MASTER_BRIGHT
    lda.w #4 : sta !TEL_GRID_VBL
    lda.w #2 : sta !BG0_MODE
    lda.w #3 : sta !BG2_MODE
    lda #$0001 : sta !SHADOW_EN
    lda #$0001 : sta !ODOM_EN

    ; One-shot at b15.0: ZERO blank gap! Keep BG1 visible while swapping 1994 sky/skyline/1994 & starting Teapot->Bunny morph!
    lda !LAST_SCENE_SW : cmp.w #$0F00 : bcs .a2_inited
    lda.w #$0F00 : sta !LAST_SCENE_SW
    stz !LSD_PAL_T                   ; Start morph palette at 100% teapot_pal!
    lda.w #6 : sta !SHADER_EN        ; SHADER_EN=6: zero-bleed RGB555 crossfade teapot_pal -> 144-color bunny_pal!
    jsr FinalizeAct2GridAndBunnyPal
    jsr SetOdom1994
    stz !ACT_ANC_EN
.a2_inited:
    ; Dispatch: b15 r0..r7 = Teapot->Bunny Morph; b15 r8..b17 r3 = Pure Front Hero Showcase; b17 r4..b18 r15 = Musical Liquid Wave!
    lda !SPC_BAR
    cmp.w #15 : beq .a2_chk15
    cmp.w #16 : beq .a2_go_hero
    cmp.w #17 : beq .a2_chk17
    jmp .a2_wave_groove
.a2_chk15:
    lda !SPC_ROW : cmp.w #8 : bcs .a2_go_hero
    jmp .a2_morph_in
.a2_chk17:
    lda !SPC_ROW : cmp.w #4 : bcc .a2_go_hero
    jmp .a2_wave_groove
.a2_go_hero:
    jmp .a2_hero_front

.a2_morph_in:
    ; ---- b15 r0..r7 (0:22.4-0:23.2, 0.8s): 1-to-1 3DGS Morph SC_TEAPOT[0:768] -> SC_BUNNY[0:768] + RGB555 Crossfade! ----
    lda.w #!SC_TEAPOT : sta !TEL_SCENE_ID
    lda.w #!SC_BUNNY  : sta !ACT_SCENE_B
    lda.w #768 : sta !ACT_NSPLATS
    lda.w #6 : sta !TEL_VFX_MODE     ; GsuVfxMorph (Hungarian 1-to-1 Teapot -> Bunny!)
    lda.w #6 : sta !SHADER_EN        ; Smooth 5-step RGB555 crossfade teapot_pal -> bunny_pal!
    lda.w #$800E : sta !ACT_RAD_SCALE
    lda.w #$0008 : sta !ACT_FLAGS
    stz !ACT_POS_SCALE : stz !ACT_VFX_AMP
    ; Phase = row*32 + VBL_SUB*5 (0..255 across 8 rows = 48 VBlanks!)
    lda !SPC_ROW : asl a : asl a : asl a : asl a : asl a : sta !TMP0
    lda !VBL_SUB : asl a : asl a : clc : adc !VBL_SUB : clc : adc !TMP0
    cmp.w #255 : bcc .a2m_ph : lda.w #255
.a2m_ph:
    sta !ACT_VFX_PH
    ; Crossfade LSD_PAL_T = row >> 1 (0,0,1,1,2,2,3,3)
    lda !SPC_ROW : lsr a : sta !LSD_PAL_T
    ; Continuous yaw: Teapot ended at 252 (-4 deg) -> sweep smoothly 252 -> 32 (+45 deg ICONIC FRONT BUNNY!)
    lda !SPC_ROW : asl a : asl a : sta !TMP0
    lda !SPC_ROW : lsr a : clc : adc !TMP0 : clc : adc.w #252 : and #$00FF : sta !CAM_YAW
    ; Lift BG1_SCR_Y smoothly 0 -> -10 above chrome 1994!
    lda !SPC_ROW : clc : adc.w #2 : eor #$FFFF : inc a : sta !BG1_SCR_Y
    lda.w #18800 : sta !CAM_DIST
    lda.w #8 : sta !CAM_PITCH
    lda.w #5 : sta !YAW_VEL
    rts

.a2_hero_front:
    ; ---- b15 r8 .. b17 r3 (0:23.2-0:26.0, 2.8 FULL SECONDS!): PURE 144-COLOR + 3D AO FRONT-FACING STANFORD BUNNY HERO! ----
    ; ZERO waving, ZERO distortion, ZERO squash! Starts ICONIC FRONT (CAM_YAW=32) -> gentle profile (0) -> front-left (48)!
    stz !SHADER_EN : stz !ACT_POS_SCALE : stz !ACT_VFX_AMP
    lda.w #!SC_BUNNY : sta !TEL_SCENE_ID
    lda.w #768 : sta !ACT_NSPLATS    ; Full 768 back-face-culled 144-color Bunny!
    lda.w #1 : sta !TEL_VFX_MODE     ; GsuRelightToVfx (smooth rotating key-light specular + baked 3D AO!)
    lda.w #$800E : sta !ACT_RAD_SCALE
    lda.w #$000A : sta !ACT_FLAGS    ; Back-Face Cull(2) + RadScale(8)!
    lda.w #$FFF6 : sta !BG1_SCR_Y    ; Rock-steady -10 px cleanly above chrome 1994!

    lda !LAST_SCENE_SW : cmp.w #$0F08 : bcs .a2h_ok
    lda.w #$0F08 : sta !LAST_SCENE_SW
    jsr LoadBunnyPaletteOnly         ; Lock 100% pure 144-color bunny_pal in CGRAM!
.a2h_ok:
    ; Compute idx = 0..27 across b15 r8..b17 r3
    lda !SPC_BAR : cmp.w #15 : beq .a2h_15
    cmp.w #16 : beq .a2h_16
    lda !SPC_ROW : clc : adc.w #24 : bra .a2h_idx
.a2h_15:
    lda !SPC_ROW : sec : sbc.w #8 : bra .a2h_idx
.a2h_16:
    lda !SPC_ROW : clc : adc.w #8
.a2h_idx:
    ; Smooth proud 3D orbit from lookup table: starts ICONIC FRONT (32) -> SIGGRAPH profile (0) -> front-left 3/4 (48)!
    asl a : tax
    lda.l BunnyHeroYawLut,x : sta !CAM_YAW
    lda !SPC_KICK_ENVX : asl a : asl a : asl a : sta !TMP0
    lda.w #18400 : sec : sbc !TMP0 : sta !CAM_DIST
    lda.w #8 : sta !CAM_PITCH
    lda !TEL_VBLANKS : asl a : clc : adc !CAM_YAW : and #$00FF : sta !ACT_VFX_PH
    lda.w #4 : sta !YAW_VEL
    rts

.a2_wave_groove:
    ; ---- b17 r4 .. b18 r15 (0:26.0-0:28.8, 2.8s): SMOOTH EASE-IN MUSICAL LIQUID WAVE -> SEAMLESS b19 MORPH! ----
    stz !SHADER_EN : stz !BG2_SCR_Y
    lda.w #!SC_BUNNY : sta !TEL_SCENE_ID
    lda.w #576 : sta !ACT_NSPLATS
    lda.w #3 : sta !TEL_VFX_MODE     ; GsuVfxWobble musical liquid wave!
    lda.w #$800E : sta !ACT_RAD_SCALE
    lda.w #$0008 : sta !ACT_FLAGS
    stz !ACT_POS_SCALE               ; Clean wave without jarring shockwave pop!

    ; Compute idx = 0..27 across b17 r4..b18 r15
    lda !SPC_BAR : cmp.w #17 : bne .a2w_18
    lda !SPC_ROW : sec : sbc.w #4 : bra .a2w_idx
.a2w_18:
    lda !SPC_ROW : clc : adc.w #12
.a2w_idx:
    sta !TMP0                        ; idx = 0..27
    ; Gentle continuous orbit from 48 -> 0 (matching b19 r0 starting yaw = 0 cleanly!)
    asl a : sta !TMP1
    lda.w #48 : sec : sbc !TMP1 : and #$00FF : sta !CAM_YAW
    ; Smooth ease-in of liquid wave amplitude over idx 0..7 (0 -> 2400), then full audio-reactive groove!
    lda !TMP0 : cmp.w #8 : bcs .a2w_full
    asl a : asl a : asl a : asl a : asl a : asl a : sta !TMP1 ; idx * 64
    asl a : asl a : clc : adc !TMP1 : sta !ACT_VFX_AMP        ; idx * 320 (0 -> 2240 smooth ramp, ZERO pop!)
    bra .a2w_hop
.a2w_full:
    lda.l $7E0000+!EQ_RAW+0 : and #$000F : sta !TMP1
    lda.l $7E0000+!EQ_RAW+3 : and #$000F : clc : adc !TMP1
    asl a : asl a : asl a : asl a : asl a : asl a : clc : adc.w #1600 : sta !ACT_VFX_AMP
.a2w_hop:
    ; Subtle rhythmic hop above 1994 (starts at -10, eases into gentle groove)
    lda !SPC_ROW : and #$0007 : asl a : tax
    lda.l BunnyHopLut,x : lsr a : clc : adc.w #8 : eor #$FFFF : inc a : sta !BG1_SCR_Y
    lda !SPC_KICK_ENVX : asl a : asl a : asl a : sta !TMP1
    lda.w #18800 : sec : sbc !TMP1 : sta !CAM_DIST
    lda.w #8 : sta !CAM_PITCH
    lda !TEL_VBLANKS : asl a : asl a : clc : adc !TEL_VBLANKS : and #$00FF : sta !ACT_VFX_PH
    lda.w #$FFFA : sta !YAW_VEL
    rts

BunnyHeroYawLut:
    ; 28 rows (b15 r8..b17 r3): starts ICONIC FRONT (32) -> gentle front hold -> profile (0) -> sweep back across front -> 48!
    dw 32, 32, 31, 29, 26, 23, 19, 15,  11, 7, 4, 1, 0, 0, 2, 5,  9, 14, 19, 24, 29, 34, 38, 42,  45, 47, 48, 48

BunnyHopLut:
    dw 0, 0, 8, 16, 20, 16, 8, 0
BunnySquashLut:
    dw -6800, -3200, 2400, 6400, 7600, 6400, 2400, -4800

; ============================================================================
; ACT III · Bars 19..22 "2029 / T-800" (4 FULL UNBROKEN INDUSTRIAL BARS = 6.4s!)
; ============================================================================
Act3_Dragon:
    lda #$0003 : sta !TEL_ACT
    stz !COMP_WIN : stz !FROZEN_BG1 : stz !SHADOW_EN
    stz !SPARK_MODE : stz !MOSAIC_LVL : stz !EQ_EN : stz !CAPTION_ID
    lda.w #$FFF8 : sta !BG1_SCR_Y    ; v12: Lift T-800 UP -8 px so chin clears chrome 2029 cleanly!
    lda.w #$0005 : sta !VIS_MODE
    lda.w #15 : sta !MASTER_BRIGHT

    lda !SPC_BAR
    cmp.w #19 : beq .a3_morph
    cmp.w #20 : bne + : jmp .a3_cryo_quench : +
    cmp.w #21 : beq .a3_chk21
    ; Bar 22: Full newly hardened gleaming high-contrast T2 Mirror-Chrome T-800 hero showcase!
    jmp .a3_mri_hold
.a3_chk21:
    ; b21 r0..r8: Finish 3D Cryo-Laser Quench; b21 r9..b22 r15 (2.35 FULL SECONDS!): Hardened T2 Mirror Chrome Hold!
    lda !SPC_ROW : cmp.w #9 : bcs + : jmp .a3_cryo_quench : +
    jmp .a3_mri_hold

.a3_morph:
    stz !LASER_EN : stz !HUD_EN : stz !BG2_SCR_Y
    lda.w #6 : sta !SHADER_EN        ; v12.7: Smooth 5-step RGB555 crossfade 144-color bunny_pal -> endo_molten_pal!
    lda.w #4 : sta !TEL_GRID_VBL
    lda.w #!SC_BUNNY : sta !TEL_SCENE_ID
    lda.w #!SC_ENDO768 : sta !ACT_SCENE_B
    lda.w #768 : sta !ACT_NSPLATS    ; Full 768 Hungarian-matched Bunny -> Molten T-800 splats!
    lda.w #6 : sta !TEL_VFX_MODE
    lda.w #$800E : sta !ACT_RAD_SCALE
    lda.w #8 : sta !ACT_FLAGS
    stz !ACT_RMODE
    lda.w #1 : sta !ODOM_EN

    lda !LAST_SCENE_SW : cmp.w #$1300 : bcs .m_inited
    lda.w #$1300 : sta !LAST_SCENE_SW
    stz !LSD_PAL_T                   ; Start b19 r0 at 100% 144-color bunny_pal (ZERO color pop from b18 r15!)
    jsr LoadMorphPalette
.m_inited:
    ; Smooth RGB555 crossfade bunny_pal -> endo_molten_pal across b19 r0..r15 (row >> 2 = 0..3 -> 4 at r12..15)!
    lda !SPC_ROW : lsr a : lsr a : clc : adc.w #0
    cmp.w #3 : bcc .m_lpt
    lda !SPC_ROW : cmp.w #13 : bcc .m_lpt3
    lda.w #4 : bra .m_lpt
.m_lpt3:
    lda.w #3
.m_lpt:
    sta !LSD_PAL_T
    ; v12: NEVER fire 2029 early over 1994 Bunny! Keep 1994 (r0..4) -> slot-spin (r5..11) -> LOCK 2029 (r12..15)!
    lda !SPC_ROW : cmp.w #5 : bcc .m_od1994
    cmp.w #12 : bcc .m_odspin
    lda.w #1 : sta !ODOM_EN
    jsr SetOdom2029 : bra .m_odok
.m_odspin:
    lda.w #2 : sta !ODOM_EN : bra .m_odok
.m_od1994:
    lda.w #1 : sta !ODOM_EN
.m_odok:
    ; v12.7 Fix #3: Keep 1994 deep-blue sky gradient (BG0_MODE=2) alive while 1994 cyan city is visible (r0..r7)!
    ; Only switch BG0_MODE -> 0 (deep midnight ink) atomically at b19 r8 when LoadBg2Blueprint swaps in the 2029 grid!
    lda !SPC_ROW : cmp.w #8 : bcs .m_bp
    lda.w #2 : sta !BG0_MODE
    bra .m_ph
.m_bp:
    stz !BG0_MODE : stz !BG2_SCR_Y
    lda.w #4 : sta !SPARK_MODE       ; v12.4: Rising molten embers as fiery goo takes T-800 skull form!
    lda !TEL_VBLANKS : and #$0003 : bne .m_bp_sw
    jsr SpawnMoltenEmber
.m_bp_sw:
    lda !LAST_SCENE_SW : cmp.w #$1308 : bcs .m_ph
    lda.w #$1308 : sta !LAST_SCENE_SW
    lda.w #4 : sta !BG2_MODE
    jsr LoadBg2Blueprint
.m_ph:
    lda !SPC_ROW : asl a : asl a : asl a : asl a : sta !ACT_VFX_PH
    and #$00FF : sta !CAM_YAW
    lda !SPC_ROW : xba : lsr a : sta !TMP0
    lda.w #20480 : sec : sbc !TMP0 : sta !CAM_DIST
    lda.w #6 : sta !CAM_PITCH
    rts

.a3_cryo_quench:
    ; ---- b20 r0 .. b21 r8 (25 rows = 2.50s): TRUE 3D VOLUMETRIC CRYO-LASER QUENCH (MOLTEN FIRE -> T2 MIRROR CHROME!) ----
    ; Rigid, smoothly rotating 1,024-splat T-800 (ZERO wobble!) sliced top-to-bottom by a 3D electric-cyan/white plasma ring:
    ;   ABOVE cut plane: Blinding T2 Mirror Chrome!
    ;   ON cut plane:    Blinding electric-cyan + white-hot 3D plasma ring wrapping 3D cheekbones/brow/nose/jaw!
    ;   BELOW cut plane: Blazing incandescent fiery molten magma!
    ;   Paired with 60 FPS Electric-Cyan/White HDMA Laser Beam (LASER_EN=3) pixel-locked via V_CUT_SY + flying plasma sparks!
    stz !BG0_MODE : stz !BG2_SCR_Y : stz !ACT_RMODE : stz !ACT_VFX_AMP : stz !ACT_POS_SCALE
    lda.w #1 : sta !ODOM_EN : sta !HUD_EN : sta !TEL_VFX_MODE
    lda.w #3 : sta !LASER_EN : sta !SHADER_EN ; LASER_EN=3: Electric-Cyan Cryo-Laser Beam; SHADER_EN=3: Eye Flare & Pulse!
    lda.w #4 : sta !BG2_MODE : sta !TEL_GRID_VBL : sta !ACT_ANC_EN ; ACT_ANC_EN bit 2 ($04) projects V_CUT_Y -> V_CUT_SY!
    lda.w #5 : sta !SPARK_MODE                ; SPARK_MODE=5: Crisp electric-cyan/white plasma sparks shooting off cut edges!
    lda.w #!SC_ENDO1024 : sta !TEL_SCENE_ID
    lda.w #1024 : sta !ACT_NSPLATS            ; Full 1,024-splat back-face-culled rigid rotating T-800!
    lda.w #$800E : sta !ACT_RAD_SCALE
    lda.w #$002A : sta !ACT_FLAGS             ; RadScale(8) + Back-Face Cull(2) + 3D Cryo-Laser Quench($20)!

    lda !LAST_SCENE_SW : cmp.w #$1400 : bcs .cq_inited
    lda.w #$1400 : sta !LAST_SCENE_SW
    jsr ClearSparksPool                       ; v12.9 Fix #3: Atomically clear b19 molten embers (ZERO orange->green dot!)
    lda.w #20 : sta !FLASH_LEVEL              ; Crisp BG1-only flash as rigid molten skull locks into the cryo-laser bay!
    stz !QUENCH_VBL                           ; v12.7 Fix #4: Start pure monotonic 60 Hz counter at 0 ONCE!
    lda.w #54 : sta !LASER_SY : sta !LASER_TARGET_Y : sta !PEND_LASER_Y
    jsr SetOdom2029
    jsr StageEndoQuenchPaletteOnFlip          ; v12.7: Keep b19 molten skull under endo_molten_pal until quench FB flips (ZERO calico!)
.cq_inited:
    ; v12.8: Pre-compensate 1.5x GSU pipeline latency (~11.5 VBl) + camera zoom slope so 3D plasma ring
    ;        locks DEAD-CENTER onto the 60 Hz HDMA beam (mean |dY| <= 1.5 px from crown to chin!):
    ;        V_CUT_Y = 11200 - QUENCH_VBL * 176  (176 = 16 + 32 + 128, exact for q = 0..150!)
    lda !QUENCH_VBL : asl a : asl a : asl a : asl a : sta !TMP1  ; q * 16
    asl a : clc : adc !TMP1 : sta !TMP1                          ; q * 48
    lda !QUENCH_VBL : xba : lsr a                                ; q * 128 (unsigned)
    clc : adc !TMP1 : sta !TMP1                                  ; q * 176
    lda.w #11200 : sec : sbc !TMP1 : sta !ACT_CUT_Y

    ; Row index idx = 0..24 for smooth camera push-in & rotation
    lda !SPC_BAR : cmp.w #20 : bne .cq_b21
    lda !SPC_ROW : bra .cq_idx
.cq_b21:
    lda !SPC_ROW : clc : adc.w #16
.cq_idx:
    sta !TMP0                                 ; idx = 0..24

    ; Shoot crisp electric-cyan/white plasma sparks outward left & right from the cut plane every 3 VBlanks!
    lda !TEL_VBLANKS : and #$0003 : bne .cq_cam
    jsr SpawnCryoLaserSparks
.cq_cam:
    ; Smooth menacing 3D rotation (-18 -> +18 deg) + slight +6 pitch tilt so the 3D plasma ring curves visibly in 3D!
    lda !TMP0 : asl a : sec : sbc.w #18 : and #$00FF : sta !CAM_YAW
    lda !TMP0 : asl a : asl a : asl a : asl a : asl a : asl a : sta !TMP1 ; idx * 64
    lda.w #18200 : sec : sbc !TMP1 : sta !CAM_DIST
    lda.w #6 : sta !CAM_PITCH
    lda !TEL_VBLANKS : asl a : clc : adc !CAM_YAW : and #$00FF : sta !ACT_VFX_PH
    rts

.a3_mri_hold:
    ; ---- b21 r9 .. b22 r15 (23 rows = 2.30-2.40 FULL SECONDS!): 100% HARDENED HIGH-CONTRAST T2 MIRROR-CHROME T-800! ----
    stz !LASER_EN : stz !BG0_MODE : stz !ACT_RMODE : stz !ACT_VFX_AMP : stz !ACT_POS_SCALE : stz !ACT_ANC_EN : stz !SPARK_MODE
    lda.w #1 : sta !ODOM_EN : sta !HUD_EN : sta !TEL_VFX_MODE
    lda.w #4 : sta !BG2_MODE : sta !TEL_GRID_VBL
    lda.w #3 : sta !SHADER_EN                 ; Full high-contrast T2 mirror chrome + pulsing proud white-hot crimson eyes!
    lda.w #!SC_ENDO1024 : sta !TEL_SCENE_ID
    lda.w #1024 : sta !ACT_NSPLATS            ; Full 1,024-splat back-face-culled T2 Mirror Chrome!
    lda.w #$800E : sta !ACT_RAD_SCALE
    lda.w #$000A : sta !ACT_FLAGS             ; RadScale(8) + Back-Face Cull(2) (emissive eyes >=176 NEVER culled!)
    lda.w #15 : sta !MASTER_BRIGHT
    lda !LAST_SCENE_SW : cmp.w #$1509 : bcs .mh_ok
    lda.w #$1509 : sta !LAST_SCENE_SW
    jsr ClearSparksPool                       ; v12.9 Fix #3: Clear cryo-laser sparks cleanly on b21 r9 chrome lock!
    lda.w #18 : sta !FLASH_LEVEL              ; Crisp BG1-only specular flash as laser snaps off & 144-color chrome locks!
    lda #$0001 : sta !H_DIRTY                 ; Immediately drop Ch 6/7 cryo-laser on first VBlank of b21 r9!
    jsr StageEndoPaletteOnFlip                ; v12.7 Fix #5: Atomic CGRAM swap on EXACT flip of new endo_pal FB (ZERO dark frame!)
.mh_ok:
    ; Continuous 2.35s smooth hero rotation (+30 -> -16 deg) & close-up push-in (16664 -> 15608) showing T2 mirror chrome!
    lda !SPC_BAR : cmp.w #21 : bne .mh_b22
    lda !SPC_ROW : sec : sbc.w #9 : bra .mh_idx
.mh_b22:
    lda !SPC_ROW : clc : adc.w #7
.mh_idx:
    sta !TMP0                                 ; idx = 0..22
    asl a : sta !TMP1
    lda.w #30 : sec : sbc !TMP1 : and #$00FF : sta !CAM_YAW ; Smooth reverse sweep +30 -> -14 deg (ZERO angle jump from +30!)
    lda !TMP0 : asl a : asl a : asl a : asl a : asl a : sta !TMP1 ; *32
    asl a : clc : adc !TMP1 : lsr a : sta !TMP1                    ; *48
    lda.w #16664 : sec : sbc !TMP1 : sta !CAM_DIST
    lda !TEL_VBLANKS : asl a : and #$00FF : tax
    lda.l $7E0000+!SIN256_WRAM,x : and #$00FF : bit #$0080 : beq .mh_pp : ora #$FF00
.mh_pp:
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a
    sta !CAM_PITCH
    lda !TEL_VBLANKS : asl a : clc : adc !CAM_YAW : and #$00FF : sta !ACT_VFX_PH
    rts

; ============================================================================
; ACT IV-A · Bars 23..29 REVEAL #2: STAGGERED PLOT TWIST + LIVE MinGRU INTERNALS!
;   b23..24:      "oh, by the way..." (warm-white editorial card)
;   b25..27 r7:   60 FPS STAGGERED LINE-BY-LINE CGRAM FADE-IN (#791):
;                   b25 r4  -> Line 1 "what you're hearing" (BG2 Pal 0)
;                   b25 r12 -> Line 2 "is being generated in real time" (BG2 Pal 2)
;                   b26 r6  -> Line 3 "by a neural network" (BG2 Pal 3)
;                   b26 r10..b27 r7 -> 1.4s serene soak-in!
;   b27 r8..29 r7: LIVE PROOF! All 3 palettes dim to 70% silver + subtle h1 Mint Writing Bars
;                  + Wide Centered Live Progressive Piano Roll (W4) + Live Next-Token Softmax Meter!
;   b29 r8..15:   0.8s Anechoic Dead Silence + Invisible Prep + Dark OH SHIT Pre-Render!
; ============================================================================
Act4A_Twist:
    lda #$0003 : sta !TEL_ACT
    lda #$0001 : sta !FROZEN_BG1
    stz !LASER_EN : stz !HUD_EN : stz !ODOM_EN : stz !EQ_EN : stz !CAPTION_ID
    stz !SPARK_MODE : stz !SHADOW_EN : stz !SHADER_EN : stz !BG1_FX_MODE : stz !BG2_SCR_Y : stz !BG1_SCR_Y
    stz !WANT_KALEIDO : stz !MOSAIC_LVL : stz !SCROLL_EN

    lda !SPC_BAR
    cmp.w #25 : bcc .tw_card1
    cmp.w #27 : bcs + : jmp .tw_card2 : +
    beq .tw_chk27
    cmp.w #29 : bcs + : jmp .tw_proof : +
    lda !SPC_ROW : cmp.w #8 : bcs + : jmp .tw_proof : +
    jmp .tw_silence
.tw_chk27:
    lda !SPC_ROW : cmp.w #10 : bcc + : jmp .tw_proof : +
    jmp .tw_card2

.tw_card1:
    ; ---- b23..24: "oh, by the way..." (3.2s) — v11: ONLY fade BG2 Pal 0 (NEVER MASTER_BRIGHT -> ZERO Winamp dip!) ----
    stz !COMP_WIN : stz !BG0_MODE
    lda.w #6 : sta !BG2_MODE
    lda.w #$0001 : sta !VIS_MODE
    lda.w #15 : sta !MASTER_BRIGHT   ; Keep bottom 32-Band Winamp breathing 100% continuously!
    lda !LAST_SCENE_SW : cmp.w #$1700 : bcs .c1_ok
    lda.w #$1700 : sta !LAST_SCENE_SW
    jsr ForceFullBg1Clear
    jsr LoadTwistCard1
.c1_ok:
    lda !SWAP_ACTIVE : beq .c1_vis
    rts
.c1_vis:
    lda !SPC_BAR : cmp.w #23 : bne .c1_b24
    lda !SPC_ROW : cmp.w #3 : bcs .c1_hold
    ; Fade BG2 Pal 0 smoothly 0 -> 16 across b23 r0..r2 (18 VBlanks)!
    asl a : sta !TMP0 : asl a : clc : adc !TMP0 : clc : adc !VBL_SUB
    cmp.w #16 : bcc .c1_f0 : lda.w #16
.c1_f0:
    ldx.w #2 : jsr SetTwistLineFade : rts
.c1_b24:
    lda !SPC_ROW : cmp.w #14 : bcc .c1_hold
    ; v11: Fade ONLY BG2 Pal 0 smoothly 16 -> 0 across b24 r14..r15 (12 VBlanks, Winamp Pal 1 100% untouched!)
    lda.w #15 : sec : sbc !SPC_ROW : asl a : sta !TMP0 : asl a : clc : adc !TMP0
    clc : adc.w #5 : sec : sbc !VBL_SUB ; t_rem = 11..0
    asl a : sta !TMP0 : lsr a : lsr a : clc : adc !TMP0 : lsr a ; ~ t_rem * 1.25 (13..0)
    cmp.w #16 : bcc .c1_fo : lda.w #16
.c1_fo:
    ldx.w #2 : jsr SetTwistLineFade : rts
.c1_hold:
    lda !LAST_SCENE_SW : cmp.w #$1703 : bcs .c1_ret
    lda.w #$1703 : sta !LAST_SCENE_SW
    ldx.w #2 : lda.w #16 : jsr SetTwistLineFade
.c1_ret:
    rts

.tw_card2:
    ; ---- b25..27 r9: v11 60 FPS STAGGERED FADE-IN WITH +1.8s DRAMATIC PAUSE BEFORE LINE 3! ----
    ;   b25 r0  (t=0..14):    Line 1 ("what you're hearing", Pal 0)
    ;   b25 r10 (t=60..74):   Line 2 ("is being generated in real time", Pal 2)
    ;   +1.8s dramatic pause!
    ;   b26 r12 (t=168..184): Line 3 ("by a neural network", Pal 3)
    ;   b26 r12..b27 r10:     1.0s soak-in -> Live MinGRU Internals!
    stz !COMP_WIN : stz !BG0_MODE
    lda.w #6 : sta !BG2_MODE
    lda.w #$0001 : sta !VIS_MODE
    lda !LAST_SCENE_SW : cmp.w #$1900 : bcs .c2_ok
    lda.w #$1900 : sta !LAST_SCENE_SW
    jsr LoadTwistCard2               ; Zeroes Pal 0/2/3 & preserves Winamp rows -> ZERO Winamp dip/blink!
.c2_ok:
    lda.w #15 : sta !MASTER_BRIGHT   ; Keep bottom Winamp breathing 100% continuously!
    lda !SWAP_ACTIVE : beq .c2_stagger
    rts
.c2_stagger:
    ; Compute elapsed VBlanks t = (bar - 25)*96 + row*6 + VBL_SUB (0..251)
    lda !SPC_BAR : sec : sbc.w #25 : sta !TMP4
    asl a : asl a : asl a : asl a : asl a : sta !TMP5 ; *32
    asl a : clc : adc !TMP5 : sta !TMP5               ; *96
    lda !SPC_ROW : asl a : sta !TMP4 : asl a : clc : adc !TMP4 ; row*6
    clc : adc !TMP5 : clc : adc !VBL_SUB : sta !TMP5  ; TMP5 = t (0..251)!

    ; Once t >= 186 (b26 r15..b27 r9): lock all 3 lines at full warm-white -> 1.1s serene soak-in!
    cmp.w #186 : bcc .c2_anim
    lda !LAST_SCENE_SW : cmp.w #$1A0F : bcs .c2_ret
    lda.w #$1A0F : sta !LAST_SCENE_SW
    ldx.w #2  : lda.w #16 : jsr SetTwistLineFade
    ldx.w #66 : lda.w #16 : jsr SetTwistLineFade
    ldx.w #98 : lda.w #16 : jsr SetTwistLineFade
.c2_ret:
    rts

.c2_anim:
    ; Line 1 ("what you're hearing", Pal 0 @ +2): t in [0..14] (b25 r0, 14 VBl)
    lda !TMP5 : cmp.w #14 : bcc .l1_r : lda.w #16 : bra .l1_go
.l1_r:
    sta !TMP4 : lsr a : lsr a : lsr a : clc : adc !TMP4
.l1_go:
    ldx.w #2 : jsr SetTwistLineFade

    ; Line 2 ("is being generated in real time", Pal 2 @ +66): t in [60..74] (b25 r10, 14 VBl)
    lda !TMP5 : sec : sbc.w #60 : bpl .l2_p : lda #$0000 : bra .l2_go
.l2_p:
    cmp.w #14 : bcc .l2_r : lda.w #16 : bra .l2_go
.l2_r:
    sta !TMP4 : lsr a : lsr a : lsr a : clc : adc !TMP4
.l2_go:
    ldx.w #66 : jsr SetTwistLineFade

    ; Line 3 ("by a neural network", Pal 3 @ +98): t in [168..184] (b26 r12, +1.8s pause, 16 VBl!)
    lda !TMP5 : sec : sbc.w #168 : bpl .l3_p : lda #$0000 : bra .l3_go
.l3_p:
    cmp.w #16 : bcc .l3_go : lda.w #16
.l3_go:
    ldx.w #98 : jsr SetTwistLineFade
    rts

.tw_proof:
    ; ---- b27 r10..29 r7: ON-STAGE LIVE NEURAL NETWORK INTERNALS PROOF (2.8s)! ----
    lda.w #15 : sta !MASTER_BRIGHT
    lda.w #4  : sta !COMP_WIN        ; Run real W4 (66 steps paced 1 step / 2 VBl = 2.20s -> holds 0.6s)!
    lda.w #1  : sta !BG0_MODE        ; Subtle 64-neuron Mint Writing Bars (real h1[0..63]!)
    lda.w #6  : sta !BG2_MODE        ; Keep 70% silver 3-line editorial text right above Piano Roll!
    lda.w #$0011 : sta !VIS_MODE     ; Wide Live Progressive Piano Roll (y=132..164) + Live Softmax Meter (y=184..207)!
    lda !LAST_SCENE_SW : cmp.w #$1B0A : bcs .pr_ok
    lda.w #$1B0A : sta !LAST_SCENE_SW
    lda.w #3 : sta.l $7E0000+!PR_GEN_BUF : lda #$0000 : sta.l $7E0000+!PR_GEN_CUR
    lda !TEL_VBLANKS : sta !CS_W4_VBL
    jsr DimTwistCard2AndUnleashMint  ; Dims Pal 0 + Pal 2 + Pal 3 together to 70% silver + ignites Mint Bars!
.pr_ok:
    rts

.tw_silence:
    ; ---- b29 r8..15: 0.8s DRIVER-BAKED ANECHOIC DEAD SILENCE + INVISIBLE PREP + DARK PRE-RENDER! ----
    stz !COMP_WIN : stz !BG0_MODE : stz !BG2_MODE : stz !VIS_MODE : stz !MASTER_BRIGHT
    lda !LAST_SCENE_SW : cmp.w #$1D08 : bcs .sil_pre
    lda.w #$1D08 : sta !LAST_SCENE_SW
    jsr ForceFullBg1Clear
    jsr StageObjFont16Swap           ; Invisible prep: 5 KB Act V 16x16 greets font -> OBJ $6000!
    jsr UploadBg2StarsMap            ; Invisible prep: stars + Scope + Winamp ready for b31!
    jsr LoadOhShitLsdPalettes        ; Restores ohshit_pal -> CGRAM 32..191 (clears Twist Pal 2/3 cleanly!)
.sil_pre:
    ; Pre-render OH SHIT in the dark (r11..13), then park in wai (r14..15) so b30 r0 detonates on VBlank 0!
    lda !SPC_ROW : cmp.w #11 : bcc .sil_ok
    cmp.w #14 : bcs .sil_ok
    stz !FROZEN_BG1 : stz !WANT_KALEIDO : stz !ACT_RMODE : stz !LSD_PAL_T
    stz !ACT_VFX_PH : stz !ACT_VFX_AMP : stz !ACT_POS_SCALE : stz !CAM_YAW : stz !CAM_PITCH
    lda.w #!SC_OHSHIT  : sta !TEL_SCENE_ID
    lda.w #!SC_ENDO768 : sta !ACT_SCENE_B
    lda.w #8 : sta !TEL_VFX_MODE
    lda.w #576 : sta !ACT_NSPLATS
    lda.w #$8010 : sta !ACT_RAD_SCALE
    lda.w #8 : sta !ACT_FLAGS
    lda.w #4 : sta !TEL_GRID_VBL
    lda.w #22400 : sta !CAM_DIST
.sil_ok:
    rts

; ============================================================================
; ACT IV-B & IV-C · Bars 30..38 "OH SHIT" -> LSD MELTDOWN -> 1993 <-> 2026!
; ============================================================================
Act4_BigBang:
    lda #$0004 : sta !TEL_ACT
    stz !COMP_WIN : stz !FROZEN_BG1 : stz !CAPTION_ID : stz !ODOM_EN
    stz !LASER_EN : stz !MOSAIC_LVL : stz !BG1_FX_MODE : stz !SHADOW_EN
    lda.w #15 : sta !MASTER_BRIGHT

    lda !SPC_BAR
    cmp.w #30 : beq .a4_ohshit
    cmp.w #33 : bcs + : jmp .a4_shat_fly : +
    cmp.w #35 : bcs + : jmp .a4_kaleido : +
    cmp.w #37 : bcs + : jmp .a4_assemble : +
    jmp .a4_digits_spin

.a4_ohshit:
    ; ---- Bar 30: MONUMENTAL 3DGS "OH SHIT" SLAM (r0..7) -> S-WAVE / EXPAND / ACID (r8..15)! ----
    stz !WANT_KALEIDO : stz !HUD_EN : stz !BG0_MODE : stz !BG2_MODE : stz !VIS_MODE : stz !SPARK_MODE
    lda.w #4 : sta !TEL_GRID_VBL
    stz !ACT_RMODE
    lda.w #!SC_OHSHIT  : sta !TEL_SCENE_ID
    lda.w #!SC_ENDO768 : sta !ACT_SCENE_B
    lda.w #8 : sta !TEL_VFX_MODE
    lda.w #4 : sta !SHADER_EN
    lda.w #8 : sta !ACT_FLAGS
    stz !ACT_VFX_PH : stz !CAM_YAW : stz !CAM_PITCH

    lda !LAST_SCENE_SW : cmp.w #$1E00 : bcs .os_inited
    lda.w #$1E00 : sta !LAST_SCENE_SW
    lda.w #22 : sta !FLASH_LEVEL
.os_inited:
    lda !SPC_ROW : cmp.w #8 : bcs .os_melt
    lda.w #512 : sta !ACT_NSPLATS
    lda.w #$8010 : sta !ACT_RAD_SCALE
    stz !LSD_PAL_T : stz !ACT_VFX_AMP : stz !ACT_POS_SCALE : stz !BG1_FX_MODE
    lda !SPC_ROW : cmp.w #2 : bcs .os_hold
    beq .os_d1
    lda.w #22400 : sta !CAM_DIST : rts
.os_d1:
    lda.w #19600 : sta !CAM_DIST : rts
.os_hold:
    lda.w #17800 : sta !CAM_DIST : rts

.os_melt:
    lda.w #320 : sta !ACT_NSPLATS
    lda.w #$8013 : sta !ACT_RAD_SCALE
    lda.w #4 : sta !BG1_FX_MODE
    lda !SPC_ROW : cmp.w #12 : bcs .os_w16
    lda.w #1 : sta !MELT_AMP : bra .os_sw
.os_w16:
    stz !MELT_AMP
.os_sw:
    lda !SPC_ROW : sec : sbc.w #8 : sta !TMP0
    lsr a : inc a : cmp.w #4 : bcc .os_lt : lda.w #4
.os_lt:
    sta !LSD_PAL_T
    lda !TMP0 : asl a : asl a : asl a : sta !TMP1
    lda !TMP0 : asl a : asl a : clc : adc !TMP1 : sta !ACT_VFX_AMP
    lda !TEL_VBLANKS : asl a : asl a : clc : adc !TEL_VBLANKS : and #$00FF : sta !ACT_POS_SCALE
    lda !TMP0 : xba : asl a : asl a : sta !TMP1
    lda !TMP0 : asl a : asl a : asl a : asl a : asl a : asl a : asl a
    sta !TMP2 : lda !TMP1 : sec : sbc !TMP2 : sta !TMP1
    lda.w #17800 : sec : sbc !TMP1 : sta !CAM_DIST
    rts

.a4_shat_fly:
    ; ---- Bars 31..32: SILKY-SMOOTH LSD MELTDOWN (v12.9 Fix #4: 60 Hz continuous phase/yaw + 100% Bayer plasma!) ----
    stz !WANT_KALEIDO : stz !HUD_EN : stz !BG0_MODE : stz !EQ_EN : stz !CAPTION_ID : stz !SPARK_MODE
    lda.w #$000D : sta !VIS_MODE
    lda.w #5  : sta !BG2_MODE
    lda.w #2  : sta !SHADER_EN
    lda.w #3  : sta !TEL_GRID_VBL    ; v12.9: 3-VBl grid (up to 20 FPS liquid motion!)
    stz !ACT_RMODE

    lda !LAST_SCENE_SW : cmp.w #$1F00 : bcs .sf_ok
    lda.w #$1F00 : sta !LAST_SCENE_SW
    lda.w #26 : sta !FLASH_LEVEL
    jsr LoadKaleidoPalette
    jsr SpawnRadialSparkBurst
.sf_ok:
    ; Continuous unbroken 60 Hz monotonic orbit across b31 -> b32 -> b33 (ZERO yaw jumps!)
    lda !TEL_VBLANKS : lsr a : clc : adc !TEL_VBLANKS : and #$00FF : sta !CAM_YAW
    lda !SPC_BAR : cmp.w #32 : bne + : jmp .sf_b32_invert : +

    ; ---- Bar 31: OH SHIT -> ACID T-800 (r0..7) -> ACID UTAH TEAPOT (r8..15) VORTEX! ----
    lda.w #224   : sta !ACT_NSPLATS
    lda.w #8     : sta !TEL_VFX_MODE
    lda.w #$8014 : sta !ACT_RAD_SCALE
    lda.w #$0048 : sta !ACT_FLAGS    ; v12.9: Bit 6 ($40) forces 100% ethereal Bayer plasma -> ZERO solid-blob pop @ 0:49.0!
    lda.w #4     : sta !BG1_FX_MODE : lda.w #1 : sta !MELT_AMP
    lda !TEL_VBLANKS : asl a : and #$00FF : sta !ACT_POS_SCALE ; 2.5x smoother liquid swirl!
    lda !SPC_ROW : cmp.w #8 : bcs .b31_tea
    lda.w #!SC_OHSHIT  : sta !TEL_SCENE_ID
    lda.w #!SC_ENDO768 : sta !ACT_SCENE_B
    ; Continuous 60 Hz sub-row v = row*6 + VBL_SUB (0..47) -> ph = v*5 + (v>>2) (0..247, ZERO 10 Hz staircase!)
    lda !SPC_ROW : asl a : sta !TMP0 : asl a : clc : adc !TMP0 : clc : adc !VBL_SUB : sta !TMP0
    asl a : asl a : clc : adc !TMP0 : sta !TMP1
    lda !TMP0 : lsr a : lsr a : clc : adc !TMP1 : cmp.w #255 : bcc .b31_p0 : lda.w #255
.b31_p0:
    sta !ACT_VFX_PH
    lda !TMP0 : clc : adc.w #84 : sta !ACT_VFX_AMP ; smooth 84 -> 131
    lda.w #15800 : sta !CAM_DIST
    lda.w #5 : sta !CAM_PITCH
    rts
.b31_tea:
    lda.w #!SC_ENDO768 : sta !TEL_SCENE_ID
    lda.w #!SC_TEAPOT  : sta !ACT_SCENE_B
    lda !SPC_ROW : sec : sbc.w #8 : asl a : sta !TMP0 : asl a : clc : adc !TMP0 : clc : adc !VBL_SUB : sta !TMP0
    asl a : asl a : clc : adc !TMP0 : sta !TMP1
    lda !TMP0 : lsr a : lsr a : clc : adc !TMP1 : cmp.w #255 : bcc .b31_p1 : lda.w #255
.b31_p1:
    sta !ACT_VFX_PH
    lda.w #128 : sta !ACT_VFX_AMP
    lda.w #15200 : sta !CAM_DIST
    lda.w #6 : sta !CAM_PITCH
    rts

.sf_b32_invert:
    ; ---- Bar 32: UTAH TEAPOT -> STANFORD BUNNY 3D KELVIN SPHERE INVERSION! ----
    lda.w #!SC_TEAPOT : sta !TEL_SCENE_ID
    lda.w #!SC_BUNNY  : sta !ACT_SCENE_B
    lda.w #208   : sta !ACT_NSPLATS
    lda.w #9     : sta !TEL_VFX_MODE
    lda.w #4     : sta !BG1_FX_MODE
    lda.w #1     : sta !MELT_AMP     ; Smooth ±8 px ripple (never jarring!)
    lda.w #$8014 : sta !ACT_RAD_SCALE
    lda.w #$0048 : sta !ACT_FLAGS    ; Bit 6 ($40) = 100% ethereal Bayer plasma!

    lda !LAST_SCENE_SW : cmp.w #$2000 : bcs .b32_ok
    lda.w #$2000 : sta !LAST_SCENE_SW
.b32_ok:
    ; Continuous 60 Hz v = row*6 + VBL_SUB (0..95)
    lda !SPC_ROW : asl a : sta !TMP0 : asl a : clc : adc !TMP0 : clc : adc !VBL_SUB : sta !TMP0
    ; Smooth morph phase 0 -> 255 across v = 12..84 (72 VBlanks: (v-12)*3 + ((v-12)>>1))
    cmp.w #12 : bcc .b32_m0
    cmp.w #84 : bcs .b32_m1
    sec : sbc.w #12 : sta !TMP1 : asl a : clc : adc !TMP1 : sta !TMP2
    lda !TMP1 : lsr a : clc : adc !TMP2 : cmp.w #255 : bcc .b32_mst : lda.w #255 : bra .b32_mst
.b32_m0: lda #$0000 : bra .b32_mst
.b32_m1: lda.w #255
.b32_mst:
    sta !ACT_VFX_PH
    ; Smooth Kelvin inversion amplitude: 10000 + v * 160 + gentle kick breath (ZERO row*1024 staircase!)
    lda !TMP0 : asl a : asl a : asl a : asl a : asl a : sta !TMP1 ; v * 32
    asl a : asl a : clc : adc !TMP1 : clc : adc.w #10000 : sta !TMP1 ; 10000 + v*160
    lda !SPC_KICK_ENVX : asl a : asl a : asl a : asl a : asl a
    clc : adc !TMP1 : cmp.w #32000 : bcc .b32_ik : lda.w #32000
.b32_ik:
    sta !ACT_VFX_AMP
    lda !TEL_VBLANKS : asl a : and #$00FF : ora #$8000 : sta !ACT_POS_SCALE ; 3x smoother Kelvin swirl!
    lda !SPC_KICK_ENVX : asl a : asl a : asl a : sta !TMP1
    lda.w #14400 : sec : sbc !TMP1 : sta !CAM_DIST
    lda.w #7 : sta !CAM_PITCH
    rts

.a4_kaleido:
    ; ---- Bars 33..34: SILKY 4-WAY TRICK C DMT KALEIDOSCOPE + b34 r8..15 WARP COLLAPSE! ----
    lda #$0001 : sta !WANT_KALEIDO
    stz !BG2_MODE : stz !HUD_EN : stz !CAPTION_ID : stz !EQ_EN
    lda.w #$000D : sta !VIS_MODE
    lda.w #4  : sta !BG1_FX_MODE
    lda.w #1  : sta !MELT_AMP
    lda.w #2  : sta !SHADER_EN
    stz !BG0_MODE
    lda !LAST_SCENE_SW : cmp.w #$2100 : bcs .ka_m_ok
    lda.w #$2100 : sta !LAST_SCENE_SW
    lda.w #24 : sta !FLASH_LEVEL
    jsr LoadBg2VisOnlyMap
.ka_m_ok:
    stz !SPARK_MODE
    lda.w #3  : sta !TEL_GRID_VBL    ; v12.9: Silky 3-VBl grid!
    lda.w #!SC_BUNNY    : sta !TEL_SCENE_ID
    lda.w #!SC_ENDO1024 : sta !ACT_SCENE_B
    lda.w #240 : sta !ACT_NSPLATS
    stz !ACT_RMODE
    lda.w #10  : sta !TEL_VFX_MODE
    lda.w #$004C : sta !ACT_FLAGS    ; Kaleido(4) + RadScale(8) + Ethereal Bayer($40)!

    ; Continuous 60 Hz phase (ZERO row*8 staircase!)
    lda !SPC_BAR : sec : sbc.w #33 : asl a : asl a : asl a : asl a
    clc : adc !SPC_ROW : asl a : sta !TMP0 : asl a : clc : adc !TMP0 : clc : adc !VBL_SUB ; 0..191 VBlanks
    asl a : sta !ACT_VFX_PH

    lda !SPC_BAR : cmp.w #34 : bne .ka_peak
    lda !SPC_ROW : cmp.w #8 : bcc .ka_peak
    ; Smooth 60 Hz warp collapse over b34 r8..15 (48 VBlanks)
    sec : sbc.w #8 : asl a : sta !TMP0 : asl a : clc : adc !TMP0 : clc : adc !VBL_SUB ; 0..47
    lda.w #47 : sec : sbc !TMP0 : sta !TMP1 ; rem = 47..0
    asl a : asl a : asl a : asl a : asl a : asl a : asl a : asl a ; rem * 256 (12032 -> 0)
    sta !ACT_VFX_AMP
    lda !TMP1 : asl a : clc : adc.w #24 : xba : and #$FF00 : sta !TMP2
    lda !TEL_VBLANKS : asl a : and #$00FF : ora !TMP2 : sta !ACT_POS_SCALE
    lda !TMP1 : lsr a : lsr a : lsr a : clc : adc.w #$800B : sta !ACT_RAD_SCALE
    lda.w #16000 : sta !CAM_DIST
    bra .ka_rot

.ka_peak:
    ; v12.9: ZERO odd/even row CAM_DIST ping-pong -> silky continuous kick-breathing distance & lush bokeh!
    lda !SPC_KICK_ENVX : asl a : asl a : asl a : asl a : asl a
    clc : adc.w #14000 : sta !ACT_VFX_AMP
    lda !TEL_VBLANKS : asl a : and #$00FF : ora #$8000 : sta !ACT_POS_SCALE ; 2.5x smoother kaleido flow!
    lda !SPC_KICK_ENVX : asl a : asl a : asl a : asl a : sta !TMP0
    lda.w #17200 : sec : sbc !TMP0 : sta !CAM_DIST
    lda.w #$8013 : sta !ACT_RAD_SCALE

.ka_rot:
    ; Continuous unbroken 60 Hz yaw matching b31..b32!
    lda !TEL_VBLANKS : lsr a : clc : adc !TEL_VBLANKS : and #$00FF : sta !CAM_YAW
    lda !TEL_VBLANKS : lsr a : and #$001F : clc : adc.w #10 : sta !CAM_PITCH
    stz !BG1_SCR_X : stz !BG1_SCR_Y  ; ZERO +10 px beat-jitter punch -> liquid silk!
    rts

.a4_assemble:
    ; ---- Bars 35..36: PARTICLES CONVERGE INTO ALIVE SWAYING SILVER-CHROME 1993 (ZERO KALEIDOSCOPE EGG BLOB!) ----
    stz !WANT_KALEIDO : stz !SPARK_MODE : stz !HUD_EN : stz !BG1_FX_MODE : stz !EQ_EN : stz !CAPTION_ID
    lda.w #$000D : sta !VIS_MODE
    lda.w #5 : sta !BG2_MODE
    stz !BG1_SCR_X : stz !BG1_SCR_Y
    lda.w #3 : sta !BG0_MODE
    lda.w #!SC_DIGITS_1993 : sta !TEL_SCENE_ID
    lda.w #!SC_DIGITS_2026 : sta !ACT_SCENE_B
    lda.w #512 : sta !ACT_NSPLATS
    stz !SHADER_EN                   ; Use dedicated dual-palette digits_morph_pal (32..111 silver, 112..191 gold!)
    ; Continuous 3D showcase sway + beat zoom from the exact moment 1993 coalesces!
    lda !SPC_KICK_ENVX : asl a : asl a : asl a : asl a : sta !TMP0
    lda.w #15800 : sec : sbc !TMP0 : sta !CAM_DIST
    lda !TEL_VBLANKS : asl a : and #$00FF : tax
    lda.l $7E0000+!SIN256_WRAM,x : and #$00FF : bit #$0080 : beq .as_yp : ora #$FF00
.as_yp:
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a ; ±16 yaw sway!
    and #$00FF : sta !CAM_YAW
    txa : clc : adc.w #64 : and #$00FF : tax
    lda.l $7E0000+!SIN256_WRAM,x : and #$00FF : bit #$0080 : beq .as_pp : ora #$FF00
.as_pp:
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a
    clc : adc.w #4 : sta !CAM_PITCH

    lda !LAST_SCENE_SW : cmp.w #$2300 : bcs .as_inited
    lda.w #$2300 : sta !LAST_SCENE_SW
    jsr ForceFullBg1Clear
    lda #$0002 : sta !HIDE_BG1_FLIP  ; v12.3: Guarantee stale Kaleidoscope flip is ALWAYS skipped (ZERO egg blob!)
    lda.w #24 : sta !FLASH_LEVEL     ; Crisp flash out of Kaleidoscope into rainbow bars + 1993!
    jsr UploadBg2StarsMap
    jsr LoadDigitsMorphPalette
.as_inited:
    lda !SPC_BAR : cmp.w #35 : bne .as_b36
    lda.w #3 : sta !TEL_GRID_VBL
    lda.w #1 : sta !ACT_RMODE
    lda.w #4 : sta !TEL_VFX_MODE
    stz !ACT_FLAGS : stz !ACT_VFX_PH
    lda.w #15 : sec : sbc !SPC_ROW : xba : asl a : asl a : asl a : sta !ACT_VFX_AMP
    rts
.as_b36:
    lda.w #4 : sta !TEL_GRID_VBL
    stz !ACT_RMODE : stz !ACT_VFX_AMP : stz !ACT_VFX_PH
    lda.w #6 : sta !TEL_VFX_MODE     ; GsuVfxMorph @ phase=0 -> pure silver 1993 ready for b37 morph!
    lda.w #$8012 : sta !ACT_RAD_SCALE
    lda.w #8 : sta !ACT_FLAGS
    lda !LAST_SCENE_SW : cmp.w #$2400 : bcs .as_36ok
    lda.w #$2400 : sta !LAST_SCENE_SW
    lda.w #20 : sta !FLASH_LEVEL
.as_36ok:
    rts

.a4_digits_spin:
    ; ---- Bars 37..38 (0:57.6..1:00.8): REAL 3DGS DIGIT-BY-DIGIT SWIRL-MORPH 1993 <-> 2026! ----
    stz !WANT_KALEIDO : stz !SPARK_MODE : stz !HUD_EN : stz !EQ_EN : stz !CAPTION_ID : stz !BG1_FX_MODE
    lda.w #$000D : sta !VIS_MODE
    lda.w #5 : sta !BG2_MODE
    lda.w #3 : sta !BG0_MODE
    stz !SHADER_EN
    lda.w #4 : sta !TEL_GRID_VBL
    lda.w #!SC_DIGITS_1993 : sta !TEL_SCENE_ID
    lda.w #!SC_DIGITS_2026 : sta !ACT_SCENE_B
    lda.w #512 : sta !ACT_NSPLATS
    stz !ACT_RMODE : stz !ACT_VFX_AMP
    lda.w #6 : sta !TEL_VFX_MODE     ; GsuVfxMorph (Block 9): 1->2, 9->0, 9->2, 3->6 3D tornado swirl + dual palette!
    lda.w #$8012 : sta !ACT_RAD_SCALE
    lda.w #8 : sta !ACT_FLAGS

    ; Gentle alive 3D sway + beat zoom throughout both morphs!
    lda !SPC_KICK_ENVX : asl a : asl a : asl a : asl a : sta !TMP0
    lda.w #16000 : sec : sbc !TMP0 : sta !CAM_DIST
    lda !TEL_VBLANKS : asl a : and #$00FF : tax
    lda.l $7E0000+!SIN256_WRAM,x : and #$00FF : bit #$0080 : beq .dm_yp : ora #$FF00
.dm_yp:
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a ; ±16 deg gentle 3D sway!
    and #$00FF : sta !CAM_YAW
    txa : clc : adc.w #64 : and #$00FF : tax
    lda.l $7E0000+!SIN256_WRAM,x : and #$00FF : bit #$0080 : beq .dm_pp : ora #$FF00
.dm_pp:
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a
    clc : adc.w #4 : sta !CAM_PITCH

    lda !SPC_BAR : cmp.w #37 : bne .dm_b38
    ; Bar 37: r0..r2 hold silver 1993 -> r3..r12 (1.0s) smooth 1993->2026 morph -> r13..r15 hold molten gold 2026!
    lda !SPC_ROW : cmp.w #3 : bcc .dm_0
    cmp.w #13 : bcs .dm_255
    sec : sbc.w #3 : asl a : asl a : sta !TMP1 : asl a : asl a : clc : adc !TMP1 : clc : adc !TMP1 ; *24
    clc : adc !VBL_SUB : clc : adc !VBL_SUB : clc : adc !VBL_SUB : clc : adc !VBL_SUB              ; + VBL_SUB*4
    cmp.w #255 : bcc .dm_st37 : lda.w #255
.dm_st37:
    sta !ACT_VFX_PH
    lda !SPC_ROW : cmp.w #8 : bne .dm_ret
    lda !VBL_SUB : cmp.w #2 : bcs .dm_ret
    lda.w #22 : sta !FLASH_LEVEL
    jsr SpawnRadialSparkBurst
    rts
.dm_0:
    stz !ACT_VFX_PH : rts
.dm_255:
    lda.w #255 : sta !ACT_VFX_PH : rts

.dm_b38:
    ; Bar 38: r0..r4 hold molten gold 2026 -> r5..r14 (1.0s) smooth 2026->1993 morph -> r15 silver 1993!
    lda !SPC_ROW : cmp.w #5 : bcc .dm_255
    cmp.w #15 : bcs .dm_0
    sec : sbc.w #5 : asl a : asl a : sta !TMP1 : asl a : asl a : clc : adc !TMP1 : clc : adc !TMP1 ; *24
    clc : adc !VBL_SUB : clc : adc !VBL_SUB : clc : adc !VBL_SUB : clc : adc !VBL_SUB
    cmp.w #255 : bcc .dm_inv : lda.w #255
.dm_inv:
    sta !TMP2 : lda.w #255 : sec : sbc !TMP2 : sta !ACT_VFX_PH
    lda !SPC_ROW : cmp.w #10 : bne .dm_ret
    lda !VBL_SUB : cmp.w #2 : bcs .dm_ret
    lda.w #22 : sta !FLASH_LEVEL
    jsr SpawnRadialSparkBurst
.dm_ret:
    rts

; ============================================================================
; ACT V · Bars 39..43 FULL-SIZE HERO ENCORE CAROUSEL (100% GSU-Composed OUTRO!)
; ============================================================================
Act5_Family:
    lda #$0005 : sta !TEL_ACT
    stz !COMP_WIN : stz !FROZEN_BG1 : stz !WANT_KALEIDO
    stz !ODOM_EN : stz !SPARK_MODE : stz !SHADOW_EN
    stz !LASER_EN : stz !BG1_FX_MODE : stz !CRT_PHASE : stz !EQ_EN : stz !CAPTION_ID
    lda.w #15 : sta !MASTER_BRIGHT
    lda.w #2 : sta !BG0_MODE
    lda #$0001 : sta !BG2_MODE
    lda #$0001 : sta !SCROLL_EN
    lda.w #$0002 : sta !VIS_MODE
    lda.w #4 : sta !TEL_GRID_VBL
    stz !ACT_RMODE : stz !BG1_SCR_Y

    lda !LAST_SCENE_SW : cmp.w #$2700 : bcs .a5_base_ok
    lda.w #$2700 : sta !LAST_SCENE_SW
    jsr ForceFullBg1Clear            ; v12.3: Hide stale 1993/2026 BEFORE Act V BG2 mountain+logo swap!
    lda.w #31 : sta !FLASH_LEVEL     ; Clean 2-frame white flash masks BG2 swap + Teapot cut (ZERO blue slab / black tiles!)
    jsr LoadAct5FamilyAndLogo
.a5_base_ok:

    lda !SPC_BAR
    cmp.w #40 : bcc .e_b39_teapot
    bne + : jmp .e_b40_bunny : +
    cmp.w #41 : bne + : jmp .e_b41_endo : +
    jmp .e_b42_2026

.e_b39_teapot:
    stz !HUD_EN : stz !SHADER_EN : stz !ACT_VFX_AMP : stz !ACT_POS_SCALE
    lda.w #1 : sta !TEL_VFX_MODE     ; v12.6: Smooth 144-color GsuRelightToVfx + 3D Crevice AO!
    lda.w #!SC_TEAPOT : sta !TEL_SCENE_ID
    lda.w #1024 : sta !ACT_NSPLATS
    lda.w #$8011 : sta !ACT_RAD_SCALE
    lda.w #$000A : sta !ACT_FLAGS    ; Back-Face Cull(2) + RadScale(8) (NO GBuf bit 0!)
    lda !LAST_SCENE_SW : cmp.w #$2701 : bcs .b39_ok
    lda.w #$2701 : sta !LAST_SCENE_SW
    jsr ForceFullBg1Clear
    lda #$0002 : sta !HIDE_BG1_FLIP  ; v12.3: Guarantee stale 1993/2026 slab NEVER leaks into Act V!
    jsr StageTeapotPaletteOnFlip     ; v12.7 Fix #5: Flip-synced palette commit!
.b39_ok:
    lda !SPC_KICK_ENVX : asl a : asl a : asl a : asl a : sta !TMP0
    lda.w #18800 : sec : sbc !TMP0 : sta !CAM_DIST
    lda !SPC_ROW : asl a : asl a : asl a : clc : adc.w #16 : and #$00FF : sta !CAM_YAW
    lda.w #6 : sta !CAM_PITCH
    lda !TEL_VBLANKS : asl a : clc : adc !CAM_YAW : and #$00FF : sta !ACT_VFX_PH
    rts

.e_b40_bunny:
    stz !HUD_EN : stz !SHADER_EN : stz !ACT_VFX_AMP : stz !ACT_POS_SCALE
    lda.w #!SC_BUNNY : sta !TEL_SCENE_ID
    lda.w #!SC_ENDO768 : sta !ACT_SCENE_B
    lda.w #768 : sta !ACT_NSPLATS    ; v12.7: Full 768 back-face-culled 144-color Iridescent Bunny!
    lda.w #1 : sta !TEL_VFX_MODE     ; Smooth GsuRelightToVfx + 3D Crevice AO!
    lda.w #$800E : sta !ACT_RAD_SCALE
    lda.w #$000A : sta !ACT_FLAGS    ; Back-Face Cull(2) + RadScale(8)!
    lda !LAST_SCENE_SW : cmp.w #$2800 : bcs .b40_chk_flip
    lda.w #$2800 : sta !LAST_SCENE_SW
    jsr StageBunnyPaletteOnFlip      ; v12.9 Fix #5: ZERO ForceFullBg1Clear -> atomic Teapot->Bunny swap (ZERO blank frames!)
.b40_chk_flip:
    lda !DEFER_PAL_ARM : ora !DEFER_PAL_FLIP : bne .b40_ok
    lda.w #$FFF8 : sta !BG1_SCR_Y    ; Keep Teapot's y=0 until Bunny FB + bunny_pal flip atomically!
.b40_ok:
    lda !SPC_KICK_ENVX : asl a : asl a : asl a : sta !TMP0
    lda.w #18400 : sec : sbc !TMP0 : sta !CAM_DIST
    ; Start at iconic front (CAM_YAW=32) and glide smoothly across profile & front-left!
    lda !SPC_ROW : asl a : asl a : clc : adc.w #24 : and #$00FF : sta !CAM_YAW
    lda.w #8 : sta !CAM_PITCH
    lda !TEL_VBLANKS : asl a : clc : adc !CAM_YAW : and #$00FF : sta !ACT_VFX_PH
    rts

.e_b41_endo:
    lda.w #!SC_ENDO1024 : sta !TEL_SCENE_ID
    lda.w #1024 : sta !ACT_NSPLATS   ; v12: Full 1,024 back-face-culled T-800!
    lda.w #1  : sta !TEL_VFX_MODE
    lda !TEL_VBLANKS : asl a : asl a : and #$00FF : sta !ACT_VFX_PH
    stz !ACT_VFX_AMP : stz !ACT_POS_SCALE : stz !ACT_ANC_EN
    lda.w #$800E : sta !ACT_RAD_SCALE
    lda.w #$000A : sta !ACT_FLAGS    ; RadScale(8) + Back-Face Cull(2)!
    lda !LAST_SCENE_SW : cmp.w #$2900 : bcs .b41_chk_flip
    lda.w #$2900 : sta !LAST_SCENE_SW
    stz !HUD_EN : stz !SHADER_EN     ; v12.7: Keep Bunny pure synthwave (ZERO brackets/flash) until T-800 FB flips!
    jsr StageEndoPaletteOnFlip       ; v12.7: Atomic CGRAM swap on EXACT flip of T-800 FB!
.b41_chk_flip:
    lda !DEFER_PAL_ARM : ora !DEFER_PAL_FLIP : beq .b41_live
    lda.w #$FFF8 : sta !BG1_SCR_Y    ; Keep Bunny's -8 px position until T-800 FB flips!
    bra .b41_ok
.b41_live:
    lda.w #1  : sta !HUD_EN
    lda.w #3  : sta !SHADER_EN
    lda.w #$FFF4 : sta !BG1_SCR_Y    ; v12.1: Lift -12 px so jaw & HUD brackets sit cleanly ABOVE Act V Winamp EQ!
.b41_ok:
    lda !SPC_ROW : xba : sta !TMP0
    lda.w #19456 : sec : sbc !TMP0 : sta !CAM_DIST
    lda !SPC_ROW : sec : sbc.w #8 : asl a : asl a : and #$00FF : sta !CAM_YAW
    lda.w #4 : sta !CAM_PITCH
    rts

.e_b42_2026:
    stz !HUD_EN : stz !TEL_VFX_MODE
    lda #$0001 : sta !SHADER_EN
    lda.w #!SC_DIGITS : sta !TEL_SCENE_ID
    lda.w #1024 : sta !ACT_NSPLATS
    lda.w #$8012 : sta !ACT_RAD_SCALE
    lda.w #11 : sta !ACT_FLAGS
    lda !TEL_VBLANKS : asl a : asl a : and #$00FF : ora #$0001 : sta !ACT_VFX_PH
    lda !LAST_SCENE_SW : cmp.w #$2A00 : bcs .b42_ok
    lda.w #$2A00 : sta !LAST_SCENE_SW
    jsr ForceFullBg1Clear
    lda.w #31 : sta !FLASH_LEVEL     ; v12.2: Clean 2-frame white flash masks T-800->2026 palette swap!
    jsr LoadDigitsGbufSetup
.b42_ok:
    lda !SPC_KICK_ENVX : asl a : asl a : asl a : asl a : sta !TMP0
    lda.w #16000 : sec : sbc !TMP0 : sta !CAM_DIST
    lda.w #6 : sta !CAM_PITCH
    stz !ACT_VFX_AMP
    ; v12: Slow, stately golden 2026 hero showcase settling dead-center (yaw=128) into CRT-off!
    ;      ZERO jagged 360-deg mush spin & ZERO cream-yellow flash bleach at 1:09.0!
    lda !SPC_BAR : cmp.w #42 : bne .b43_settle
    lda !TEL_VBLANKS : asl a : and #$00FF : tax
    lda.l $7E0000+!SIN256_WRAM,x : and #$00FF : bit #$0080 : beq .b42_sp : ora #$FF00
.b42_sp:
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a ; ±16 gentle stately sway!
    clc : adc.w #128 : and #$00FF : sta !CAM_YAW
    rts
.b43_settle:
    ; b43 r0..r9: gently damp sway -> r10..r15: rock-solid crisp gleaming golden 2026 (yaw=128)!
    lda !SPC_ROW : cmp.w #10 : bcs .b43_lock
    lda.w #10 : sec : sbc !SPC_ROW : clc : adc.w #128 : sta !CAM_YAW
    rts
.b43_lock:
    lda.w #128 : sta !CAM_YAW
    rts

; ============================================================================
; ACT V · Bar 44 PURE WHITE TRINITRON CRT POWER-OFF (1:08.8 - 1:10.4) — v12.2 ZERO GREY BLOB!
;   b44 r0..r6  (t=0..41): Pure blazing #FFFFFF vertical CRT collapse 192px -> 2px over #000000!
;   b44 r7..r13 (t=0..41): Blazing #FFFFFF horizontal CRT beam collapses 256px -> 2x2 pinpoint!
;   b44 r14..15 (t=0..11): Pure #FFFFFF 2x2 phosphor point (Color Window, NO grey tile 253!) briskly dims!
; ============================================================================
Act5_CrtOff:
    lda #$0005 : sta !TEL_ACT
    lda #$0001 : sta !FROZEN_BG1
    stz !BG2_MODE : stz !SCROLL_EN : stz !CAPTION_ID : stz !EQ_EN : stz !HUD_EN : stz !BG1_SCR_Y
    stz !SHADER_EN : stz !VIS_MODE : stz !BOOKEND_SPARK
    lda !LAST_SCENE_SW : cmp.w #$2C00 : bcs .crt_clr_ok
    lda.w #$2C00 : sta !LAST_SCENE_SW
    jsr ForceFullBg1Clear
    lda #$0001 : sta !H_DIRTY
.crt_clr_ok:
    lda !SPC_ROW : cmp.w #7 : bcc .crt_vert
    cmp.w #14 : bcc .crt_horiz
    ; ---- r14..r15 (12 VBl = 0.20s): Pure #FFFFFF 2x2 phosphor pinpoint cooling 15 -> 3 briskly! ----
    lda.w #5 : sta !BG0_MODE
    lda.w #161 : sta !CRT_PHASE      ; WH0=127, WH1=128, y=111..112 = exact pure white 2x2 core!
    lda !SPC_ROW : sec : sbc.w #14 : asl a : sta !TMP0 : asl a : clc : adc !TMP0 : clc : adc !VBL_SUB ; 0..11
    sta !TMP0 : lda.w #15 : sec : sbc !TMP0 : bpl .cp_br : lda #$0000
.cp_br:
    sta !MASTER_BRIGHT
    rts

.crt_vert:
    ; ---- Vertical CRT Collapse (r0..r6, 42 VBlanks): 192px -> 2px pure blazing #FFFFFF over #000000! ----
    lda.w #15 : sta !MASTER_BRIGHT
    lda.w #5 : sta !BG0_MODE
    lda !SPC_ROW : asl a : sta !TMP0 : asl a : clc : adc !TMP0 : clc : adc !VBL_SUB ; t = 0..41
    sta !TMP0 : asl a : sta !TMP1
    lda !TMP0 : lsr a : lsr a : clc : adc !TMP1 : inc a
    cmp.w #96 : bcc .crt_vp_ok : lda.w #96
.crt_vp_ok:
    sta !CRT_PHASE
    rts

.crt_horiz:
    ; ---- Horizontal CRT Beam Collapse (r7..r13, 42 VBlanks): 256px -> 2x2 pure blazing #FFFFFF! ----
    lda.w #15 : sta !MASTER_BRIGHT
    lda.w #5 : sta !BG0_MODE
    lda !SPC_ROW : sec : sbc.w #7 : asl a : sta !TMP0 : asl a : clc : adc !TMP0
    clc : adc !VBL_SUB : sta !TMP0   ; t = 0..41
    asl a : clc : adc.w #97 : cmp.w #161 : bcc .ch_ok : lda.w #161
.ch_ok:
    sta !CRT_PHASE
    rts

; ============================================================================
; ACT V · Bar 45 TAIL: FINAL 2x2 PHOSPHOR BLINK -> PURE #000000 AT 71.20 s!
; ============================================================================
Act5_Tail:
    lda #$0005 : sta !TEL_ACT
    lda #$0001 : sta !FROZEN_BG1
    stz !BG2_MODE : stz !SCROLL_EN : stz !ODOM_EN : stz !BOOKEND_SPARK
    stz !SHADER_EN : stz !EQ_EN : stz !HUD_EN : stz !CAPTION_ID : stz !VIS_MODE
    lda !SPC_ROW : bne .tail_out
    lda !VBL_SUB : cmp.w #3 : bcs .tail_out
    ; First 3 VBlanks of b45 r0 (completing 0.25s brisk cool-out): final 2x2 ember (bright=2..1)!
    lda.w #5 : sta !BG0_MODE
    lda.w #161 : sta !CRT_PHASE
    lda.w #3 : sec : sbc !VBL_SUB : sta !MASTER_BRIGHT
    rts
.tail_out:
    stz !CRT_PHASE
    lda.w #6 : sta !BG0_MODE
    stz !MASTER_BRIGHT
    rts
