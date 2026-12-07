; ============================================================================
; Mode 1 Graphics, Live Fused Palettes, OAM Forged Sprites, BG1 Themes &
; 1993 SuperFX Retail HUD / Art Forge / 4-Slot Mixer Bar / Code Inspector
; ============================================================================

; BG2 Tilemap Attribute Words (Priority 1 = $2000 | Palette << 10)
!HUD_WHITE      = $2400  ; BG Pal 1
!HUD_GOLD       = $2800  ; BG Pal 2
!HUD_GREEN      = $2C00  ; BG Pal 3 (Emerald active/rule highlight)
!HUD_CYAN       = $3000  ; BG Pal 4
!HUD_SLATE      = $3400  ; BG Pal 5
!HUD_RED        = $3800  ; BG Pal 6
!HUD_OOD        = $3C00  ; BG Pal 7 (Glowing Magenta-Gold [OOD] Pill!)

; HUD Chrome Tile Indices (gen_assets.py, 112 tiles = 3,584 B)
!T_TRANS        = $0000
!T_SPACE        = $0040
!T_HTOP         = $0041
!T_HBOT         = $0042
!T_VLEFT        = $0043
!T_VRIGHT       = $0044
!T_TL           = $0045
!T_TR           = $0046
!T_BL           = $0047
!T_BR           = $0048
!T_HEART_FULL   = $0049
!T_HEART_EMPTY  = $004A
!T_STAR         = $004B
!T_ARROW        = $004C
!T_BAR_EMPTY    = $004D
!T_BAR_FULL     = $004E
!T_RAIL         = $004F
!T_DIV_L        = $0050
!T_DIV_M        = $0051
!T_DIV_R        = $0052
!T_HDR_FILL     = $0053
!T_EMBLEM       = $0054
!T_CLOCK        = $0055
!T_SPARK        = $0056
!T_BTN_A        = $0057
!T_BTN_B        = $0058
!T_BTN_X        = $0059
!T_BTN_Y        = $005A
!T_BTN_L        = $005B
!T_BTN_R        = $005C
!T_BTN_ST       = $005D
!T_BTN_SL       = $005E
!T_COIN         = $005F
!T_PB_L         = $0060
!T_PB_R         = $0061
!T_SL_TL        = $0062
!T_SL_T         = $0063
!T_SL_TR        = $0064
!T_SL_L         = $0065
!T_SL_R         = $0066
!T_SL_BL        = $0067
!T_SL_B         = $0068
!T_SL_BR        = $0069
!T_SL_IN        = $006A
!T_UP_ARR       = $006B
!T_DN_ARR       = $006C
!T_PLUS_B       = $006D
!T_BOT_RAIL     = $006E
!T_OOD_STAR     = $006F

; ============================================================================
; Prompt Index & OOD Mask Helpers (shared by main.asm & render_hud.asm)
; ============================================================================

; CalcPromptIdx: Inputs A = game_a, X = game_b, Y = game_c, !R_TMP3 = twist
;                Returns prompt_idx (0..1007) in A!
CalcPromptIdx:
    rep #$30
    ; a * 6 = a*4 + a*2
    asl a : sta !R_TMP0
    asl a : clc : adc !R_TMP0        ; a * 6
    clc : adc !R_TMP1                ; + b (caller puts game_b in !R_TMP1)
    ; * 7 = *8 - *1
    sta !R_TMP0
    asl a : asl a : asl a
    sec : sbc !R_TMP0                ; (a*6+b) * 7
    clc : adc !R_TMP2                ; + c (caller puts game_c in !R_TMP2)
    asl a : asl a                    ; * 4
    clc : adc !R_TMP3                ; + twist
    rts

; CheckOodMask: Input A = prompt_idx (0..1007) -> returns A = 0 or 1
CheckOodMask:
    rep #$30
    pha
    lsr a : lsr a : lsr a : tax
    sep #$20
    lda !GMIX_OOD_MASK,x
    rep #$20
    and.w #$00FF
    sta !R_TMP0
    pla
    and.w #$0007 : asl a : tax
    lda BitMaskTbl,x
    and !R_TMP0
    beq .com_no
    lda.w #$0001 : rts
.com_no:
    lda.w #$0000 : rts

; ============================================================================
; Live AI Palette Fusion (Exact blend_bgr555 from Bank $41 PAL_RAMPS!)
; ============================================================================

; BlendBgr555: !R_TMP0 = c1, !R_TMP1 = c2 -> returns ((c1&$7BDE)>>1)+((c2&$7BDE)>>1) in A
BlendBgr555:
    rep #$20
    lda !R_TMP0 : and.w #$7BDE : lsr a : sta !R_TMP2
    lda !R_TMP1 : and.w #$7BDE : lsr a : clc : adc !R_TMP2
    rts

; BuildFusedPalettes: Uses !CFG_PAL_A and !CFG_PAL_B -> fills !FUSED_BG_PAL & !FUSED_OBJ_PAL
BuildFusedPalettes:
    rep #$30
    ; BG1 palette: bg_ramps[pal_a][0..7] -> $0700..$070F, bg_ramps[pal_b][0..7] -> $0710..$071F
    lda !CFG_PAL_A
    cmp.w #6 : bcc + : lda.w #$0000 : +
    asl : asl : asl : asl : tax      ; pal_a * 16
    ldy.w #$0000
.bfp_bga:
    lda !GMIX_BG_RAMP,x : sta !FUSED_BG_PAL,y
    inx : inx : iny : iny : cpy.w #16 : bne .bfp_bga

    lda !CFG_PAL_B
    cmp.w #6 : bcc + : lda.w #$0001 : +
    asl : asl : asl : asl : tax      ; pal_b * 16
    ldy.w #16
.bfp_bgb:
    lda !GMIX_BG_RAMP,x : sta !FUSED_BG_PAL,y
    inx : inx : iny : iny : cpy.w #32 : bne .bfp_bgb

    ; OBJ palette 0: exact SPEC.md Section 2.2
    stz !FUSED_OBJ_PAL+0             ; 0: transparent
    lda.w #$0842 : sta !FUSED_OBJ_PAL+2  ; 1: dark ink outline

    lda !CFG_PAL_A
    cmp.w #6 : bcc + : lda.w #$0000 : +
    asl : asl : asl : tax            ; pal_a * 8
    lda !GMIX_OBJ_RAMP+0,x : sta !FUSED_OBJ_PAL+4   ; 2: ra[0]
    lda !GMIX_OBJ_RAMP+2,x : sta !FUSED_OBJ_PAL+6   ; 3: ra[1]
    lda !GMIX_OBJ_RAMP+4,x : sta !FUSED_OBJ_PAL+8   ; 4: ra[2]
    lda !GMIX_OBJ_RAMP+6,x : sta !FUSED_OBJ_PAL+22  ; 11: ra[3]

    lda !CFG_PAL_B
    cmp.w #6 : bcc + : lda.w #$0001 : +
    asl : asl : asl : tax            ; pal_b * 8
    lda !GMIX_OBJ_RAMP+0,x : sta !FUSED_OBJ_PAL+10  ; 5: rb[0]
    lda !GMIX_OBJ_RAMP+2,x : sta !FUSED_OBJ_PAL+12  ; 6: rb[1]
    lda !GMIX_OBJ_RAMP+4,x : sta !FUSED_OBJ_PAL+14  ; 7: rb[2]
    lda !GMIX_OBJ_RAMP+6,x : sta !FUSED_OBJ_PAL+24  ; 12: rb[3]

    ; 8..10: blend(ra[k], rb[k])
    lda !FUSED_OBJ_PAL+4  : sta !R_TMP0 : lda !FUSED_OBJ_PAL+10 : sta !R_TMP1 : jsr BlendBgr555 : sta !FUSED_OBJ_PAL+16
    lda !FUSED_OBJ_PAL+6  : sta !R_TMP0 : lda !FUSED_OBJ_PAL+12 : sta !R_TMP1 : jsr BlendBgr555 : sta !FUSED_OBJ_PAL+18
    lda !FUSED_OBJ_PAL+8  : sta !R_TMP0 : lda !FUSED_OBJ_PAL+14 : sta !R_TMP1 : jsr BlendBgr555 : sta !FUSED_OBJ_PAL+20

    ; 13: blend(rb[3], 0x7FFF)
    lda !FUSED_OBJ_PAL+24 : sta !R_TMP0 : lda.w #$7FFF : sta !R_TMP1 : jsr BlendBgr555 : sta !FUSED_OBJ_PAL+26

    lda.w #$5EFB : sta !FUSED_OBJ_PAL+28  ; 14: ivory shine
    lda.w #$7FFF : sta !FUSED_OBJ_PAL+30  ; 15: pure white
    rts

; UploadBaseCgram: Full 512 B base CGRAM template from Bank $01
UploadBaseCgram:
    sep #$20
    stz $2121
    rep #$20
    lda.w #$2200 : sta $4300
    lda.w #(BaseCgramData&$FFFF) : sta $4302
    lda.w #512 : sta $4305
    sep #$20
    lda.b #$01 : sta $4304
    lda.b #$01 : sta $420B
    rep #$20
    rts

; UploadFusedPalettes: DMAs BG Pal 0 (32 B) & OBJ Pal 0 (32 B) during VBlank!
UploadFusedPalettes:
    sep #$20
    stz $2121                        ; CGRAM index 0 (BG Pal 0)
    rep #$20
    lda.w #$2200 : sta $4300
    lda.w #!FUSED_BG_PAL : sta $4302
    lda.w #32 : sta $4305
    sep #$20
    lda.b #$7E : sta $4304
    lda.b #$01 : sta $420B

    lda.b #$80 : sta $2121           ; CGRAM index 128 (OBJ Pal 0)
    rep #$20
    lda.w #!FUSED_OBJ_PAL : sta $4302
    lda.w #32 : sta $4305
    sep #$20
    lda.b #$7E : sta $4304
    lda.b #$01 : sta $420B
    rep #$20
    rts

; DmaForgedSprites: DMAs 4 x 128 B = 512 B of SuperFX AI-forged 4bpp sprites
; from Cart SRAM $70:0600..$70:07FF into SNES OBJ VRAM $4000 (16-tile row stride!)
DmaForgedSprites:
    sep #$20
    lda.b #$80 : sta $2115
    lda.b #$70 : sta $4304           ; Source bank = $70 (Cart SRAM!)
    rep #$20
    lda.w #$1801 : sta $4300         ; Word write to VMDATAL/H

    ; Slot 0 (HERO): Tiles $00,$01 (VRAM $4000) & $10,$11 (VRAM $4100)
    lda.w #$4000 : sta $2116 : lda.w #($0600+0)   : sta $4302 : lda.w #64 : sta $4305
    sep #$20 : lda.b #$01 : sta $420B : rep #$20
    lda.w #$4100 : sta $2116 : lda.w #($0600+64)  : sta $4302 : lda.w #64 : sta $4305
    sep #$20 : lda.b #$01 : sta $420B : rep #$20

    ; Slot 1 (ENEMY): Tiles $02,$03 (VRAM $4020) & $12,$13 (VRAM $4120)
    lda.w #$4020 : sta $2116 : lda.w #($0600+128) : sta $4302 : lda.w #64 : sta $4305
    sep #$20 : lda.b #$01 : sta $420B : rep #$20
    lda.w #$4120 : sta $2116 : lda.w #($0600+192) : sta $4302 : lda.w #64 : sta $4305
    sep #$20 : lda.b #$01 : sta $420B : rep #$20

    ; Slot 2 (HAZARD): Tiles $04,$05 (VRAM $4040) & $14,$15 (VRAM $4140)
    lda.w #$4040 : sta $2116 : lda.w #($0600+256) : sta $4302 : lda.w #64 : sta $4305
    sep #$20 : lda.b #$01 : sta $420B : rep #$20
    lda.w #$4140 : sta $2116 : lda.w #($0600+320) : sta $4302 : lda.w #64 : sta $4305
    sep #$20 : lda.b #$01 : sta $420B : rep #$20

    ; Slot 3 (PICKUP): Tiles $06,$07 (VRAM $4060) & $16,$17 (VRAM $4160)
    lda.w #$4060 : sta $2116 : lda.w #($0600+384) : sta $4302 : lda.w #64 : sta $4305
    sep #$20 : lda.b #$01 : sta $420B : rep #$20
    lda.w #$4160 : sta $2116 : lda.w #($0600+448) : sta $4302 : lda.w #64 : sta $4305
    sep #$20 : lda.b #$01 : sta $420B : rep #$20
    rts

; ============================================================================
; OAM Helpers & BuildOamFrame
; ============================================================================
OamClear:
    rep #$30
    stz !OAM_IDX
    sep #$20
    lda.b #$F0
    ldx.w #$0001
.oc_lp:
    sta !OAM_LO,x
    inx : inx : inx : inx
    cpx.w #512 : bcc .oc_lp
    rep #$20
    ldx.w #$0000
.oc_hi:
    stz !OAM_HI,x : inx : inx : cpx.w #32 : bne .oc_hi
    rts

OamHiBitTbl:
    db $02, $08, $20, $80

OamAdd:
    rep #$30
    lda !OAM_IDX : cmp.w #128 : bcc .oa_ok : rts
.oa_ok:
    asl : asl : tax
    sep #$20
    lda !OAM_X    : sta !OAM_LO+0,x
    lda !OAM_Y    : sta !OAM_LO+1,x
    lda !OAM_TILE : sta !OAM_LO+2,x
    lda !OAM_ATTR : sta !OAM_LO+3,x
    rep #$20
    lda !OAM_BIG : beq .oa_done
    lda !OAM_IDX : and.w #$0003 : tay
    lda !OAM_IDX : lsr : lsr : tax
    sep #$20
    lda !OAM_HI,x : ora OamHiBitTbl,y : sta !OAM_HI,x
    rep #$20
.oa_done:
    inc !OAM_IDX
    rts

; AddShowcaseSprites: Places the 4 AI-forged 16x16 sprites at Priority 3 ($30)
; inside the 4 beveled blueprint showcase slots at row Y_px (input A = Y_px)!
AddShowcaseSprites:
    rep #$30
    dec a : sta !OAM_Y               ; SNES OAM Y is Y-1
    lda.w #$0030 : sta !OAM_ATTR     ; Priority 3 (on top of BG2 modal!), OBJ Pal 0
    lda.w #$0001 : sta !OAM_BIG

    lda.w #48  : sta !OAM_X : lda.w #$0000 : sta !OAM_TILE : jsr OamAdd ; HERO
    lda.w #96  : sta !OAM_X : lda.w #$0002 : sta !OAM_TILE : jsr OamAdd ; ENEMY
    lda.w #144 : sta !OAM_X : lda.w #$0004 : sta !OAM_TILE : jsr OamAdd ; HAZARD
    lda.w #192 : sta !OAM_X : lda.w #$0006 : sta !OAM_TILE : jsr OamAdd ; PICKUP
    rts

; BuildOamFrame: Populates OAM shadow for current state (FORGING / PLAYING / INSPECT / MIXER)
BuildOamFrame:
    rep #$30
    jsr OamClear

    lda !TEL_STATE
    beq .bof_forge
    cmp.w #2 : beq .bof_insp
    cmp.w #3 : beq .bof_mixer
    jmp .bof_play

.bof_forge:
    ; Live AI Art Forge showcase sprites at Y = 72 (rows 9-10)!
    lda.w #72 : jsr AddShowcaseSprites
    ; Pulsing forge spark on active slot if still streaming Part 1
    lda !FORGE_ANIM : bit.w #$0002 : beq .bof_f_ret
    lda $70003C : and.w #$0003       ; V_AF_SLOT (0..3)
    asl : asl : asl : asl : sta !R_TMP0
    asl : clc : adc !R_TMP0 : clc : adc.w #48 ; 48 + slot*48
    sta !OAM_X
    lda.w #71 : sta !OAM_Y
    lda.w #$002E : sta !OAM_TILE     ; FORGE_SPARK
    lda.w #$0032 : sta !OAM_ATTR     ; Priority 3, OBJ Pal 1 (cyan)
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd
.bof_f_ret:
    rts

.bof_insp:
    ; Code + Fused Art Inspector: show 4 forged sprites at Y = 56 (rows 7-8)!
    lda.w #56 : jsr AddShowcaseSprites
    rts

.bof_mixer:
    ; 4-Slot Mixer Bar: show current 4 forged sprites at Y = 152 (rows 19-20)!
    lda.w #152 : jsr AddShowcaseSprites
    rts

; ---- STATE 1: Live 60 FPS Multi-Mechanic Gameplay OAM ----
.bof_play:
    ; 1. Hero (AI-forged Tile $00, OBJ Pal 0, Priority 2 = $20)
    lda !G_INVULN : bit.w #$0004 : bne .bp_trail
    lda !G_PX : xba : and.w #$00FF : sta !OAM_X
    lda !G_PY : xba : and.w #$00FF : dec a : sta !OAM_Y
    stz !OAM_TILE
    lda.w #$0020 : sta !OAM_ATTR
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd

    ; Optional Shield bubble
    lda !G_SHLD_TMR : beq .bp_trail
    lda !G_PX : xba : and.w #$00FF : sta !OAM_X
    lda !G_PY : xba : and.w #$00FF : dec a : sta !OAM_Y
    lda !G_FRAME : bit.w #$0004 : beq + : lda.w #$000A : bra ++ : + : lda.w #$0008 : ++
    sta !OAM_TILE
    lda.w #$0022 : sta !OAM_ATTR     ; OBJ Pal 1 (electric cyan)
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd

    ; 2. Snake Neon Trail (k = 1..trail_len-1, Tile $2A/$2C, OBJ Pal 3 = $26)
.bp_trail:
    lda !CFG_TOOLS : bit.w #$0008 : beq .bp_balls
    lda !G_TRAIL_LEN : cmp.w #2 : bcc .bp_balls
    asl a : sta !R_TMP3
    ldx.w #2
.bp_tr_lp:
    stx !R_TMP2
    lda !TRAIL_X,x : xba : and.w #$00FF : sta !OAM_X
    lda !TRAIL_Y,x : xba : and.w #$00FF : dec a : sta !OAM_Y
    lda !G_FRAME : clc : adc !R_TMP2 : bit.w #$0004 : beq + : lda.w #$002C : bra ++ : + : lda.w #$002A : ++
    sta !OAM_TILE
    lda.w #$0026 : sta !OAM_ATTR     ; OBJ Pal 3 (vivid emerald neon)
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd
    ldx !R_TMP2
    inx : inx : cpx !R_TMP3 : bne .bp_tr_lp

    ; 3. Bouncing Energy Balls (Tile $26/$28, OBJ Pal 2 = $24)
.bp_balls:
    lda !CFG_TOOLS : bit.w #$0004 : beq .bp_pickups
    ldx.w #$0000
.bp_bl_lp:
    lda !BALL_ACT,x : beq .bp_bl_nx
    stx !R_TMP2
    lda !BALL_X,x : xba : and.w #$00FF : sta !OAM_X
    lda !BALL_Y,x : xba : and.w #$00FF : dec a : sta !OAM_Y
    lda !G_FRAME : bit.w #$0004 : beq + : lda.w #$0028 : bra ++ : + : lda.w #$0026 : ++
    sta !OAM_TILE
    lda.w #$0024 : sta !OAM_ATTR     ; OBJ Pal 2 (solar gold/cyan)
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd
    ldx !R_TMP2
.bp_bl_nx:
    inx : inx : cpx.w #4 : bne .bp_bl_lp

    ; 4. Pickups (AI-forged Tile $06, OBJ Pal 0 = $20)
.bp_pickups:
    ldx.w #$0000
.bp_pk_lp:
    lda !PK_ACT,x : beq .bp_pk_nx
    stx !R_TMP2
    lda !PK_X,x : xba : and.w #$00FF : sta !OAM_X
    lda !PK_Y,x : xba : and.w #$00FF : dec a : sta !OAM_Y
    lda.w #$0006 : sta !OAM_TILE
    lda.w #$0020 : sta !OAM_ATTR
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd
    ldx !R_TMP2
.bp_pk_nx:
    inx : inx : cpx.w #4 : bne .bp_pk_lp

    ; 5. Active Enemies (AI-forged Tile $02, OBJ Pal 0 = $20)
    ldx.w #$0000
.bp_e_lp:
    lda !ENT_ACT,x : beq .bp_e_nx
    stx !R_TMP2
    lda !ENT_X,x : xba : and.w #$00FF : sta !OAM_X
    lda !ENT_Y,x : xba : and.w #$00FF : dec a : sta !OAM_Y
    lda.w #$0002 : sta !OAM_TILE
    lda.w #$0020 : sta !OAM_ATTR
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd
    ldx !R_TMP2
.bp_e_nx:
    inx : inx : cpx.w #12 : bne .bp_e_lp

    ; 6. World Obstacles: Bricks, Traffic Cars & Scrolling Pipes!
    ; Bricks (world_mask & 2): use AI-forged HAZARD ($04, Pal 0) if no pipes, else ruby $22 (Pal 7)!
    lda !CFG_WORLD : bit.w #$0002 : beq .bp_cars
    lda !CFG_WORLD : bit.w #$0001 : beq +
    lda.w #$0022 : sta !R_TMP0 : lda.w #$002E : sta !R_TMP1 : bra .bp_bk_go
+   lda.w #$0004 : sta !R_TMP0 : lda.w #$0020 : sta !R_TMP1
.bp_bk_go:
    ldx.w #$0000
.bp_bk_lp:
    lda !BRICK_ACT,x : beq .bp_bk_nx
    stx !R_TMP2
    lda BrickXTbl,x : sta !OAM_X
    lda BrickYTbl,x : dec a : sta !OAM_Y
    lda !R_TMP0 : sta !OAM_TILE
    lda !R_TMP1 : sta !OAM_ATTR
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd
    ldx !R_TMP2
.bp_bk_nx:
    inx : inx : cpx.w #20 : bne .bp_bk_lp

    ; Traffic Cars (world_mask & 4): use AI-forged HAZARD ($04) if no pipes/bricks, else cyber-car $24!
.bp_cars:
    lda !CFG_WORLD : bit.w #$0004 : beq .bp_pipes
    lda !CFG_WORLD : bit.w #$0003 : beq +
    lda.w #$0024 : sta !R_TMP0 : lda.w #$002E : sta !R_TMP1 : bra .bp_c_go
+   lda.w #$0004 : sta !R_TMP0 : lda.w #$0020 : sta !R_TMP1
.bp_c_go:
    ldx.w #$0000
.bp_c_lp:
    lda !CAR_ACT,x : beq .bp_c_nx
    stx !R_TMP2
    lda !CAR_X,x : xba : and.w #$00FF : sta !OAM_X
    lda CarLaneYTbl,x : dec a : sta !OAM_Y
    lda !R_TMP0 : sta !OAM_TILE
    lda !R_TMP1
    ldy !CAR_VX,x : bpl + : ora.w #$0040 : + ; H-flip westbound cars!
    sta !OAM_ATTR
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd
    ldx !R_TMP2
.bp_c_nx:
    inx : inx : cpx.w #12 : bne .bp_c_lp

    ; Scrolling Pipes (world_mask & 1): top & bottom pillars with AI-forged HAZARD ($04) rims!
.bp_pipes:
    lda !CFG_WORLD : bit.w #$0001 : bne + : jmp .bp_bullets : +
    ldy !G_TW_OFF : lda PipeGapHalfTbl,y : sta !R_TMP3 ; half_g
    ldx.w #$0000
.bp_p_lp:
    lda !PIPE_ACTIVE,x : bne + : jmp .bp_p_nx : +
    stx !R_TMP2
    lda !PIPE_X,x : xba : and.w #$00FF
    cmp.w #240 : bcc + : jmp .bp_p_nx : +
    sta !R_TMP0                      ; pipe pixel X

    ; Upper rim at y = gap_y - half_g - 16
    lda !PIPE_GAPY,x : sec : sbc !R_TMP3 : sec : sbc.w #16 : sta !R_TMP1
    ; Draw rim with AI-forged HAZARD ($04, Pal 0) if y >= 20
    cmp.w #20 : bcc .bp_p_bot
    lda !R_TMP0 : sta !OAM_X
    lda !R_TMP1 : dec a : sta !OAM_Y
    lda.w #$0004 : sta !OAM_TILE
    lda.w #$0020 : sta !OAM_ATTR
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd
    ; Stack emerald pipe shafts ($0C, Pal 6) upward until y < 24
.bp_pu_lp:
    lda !R_TMP1 : sec : sbc.w #16 : sta !R_TMP1
    cmp.w #24 : bcc .bp_p_bot
    lda !R_TMP0 : sta !OAM_X
    lda !R_TMP1 : dec a : sta !OAM_Y
    lda.w #$000C : sta !OAM_TILE
    lda.w #$002C : sta !OAM_ATTR     ; OBJ Pal 6 (emerald steel)
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd
    bra .bp_pu_lp

.bp_p_bot:
    ldx !R_TMP2
    ; Lower rim at y = gap_y + half_g
    lda !PIPE_GAPY,x : clc : adc !R_TMP3 : sta !R_TMP1
    cmp.w #196 : bcs .bp_p_nx
    lda !R_TMP0 : sta !OAM_X
    lda !R_TMP1 : dec a : sta !OAM_Y
    lda.w #$0004 : sta !OAM_TILE
    lda.w #$0020 : sta !OAM_ATTR
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd
.bp_pb_lp:
    lda !R_TMP1 : clc : adc.w #16 : sta !R_TMP1
    cmp.w #194 : bcs .bp_p_nx
    lda !R_TMP0 : sta !OAM_X
    lda !R_TMP1 : dec a : sta !OAM_Y
    lda.w #$000C : sta !OAM_TILE
    lda.w #$002C : sta !OAM_ATTR
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd
    bra .bp_pb_lp

.bp_p_nx:
    ldx !R_TMP2
    inx : inx : cpx.w #4 : beq + : jmp .bp_p_lp : +

    ; 7. Player Bullets (0..5, 8x8, OBJ Pal 1 = $22)
.bp_bullets:
    ldx.w #$0000
.bp_pbl_lp:
    lda !PBUL_ACT,x : beq .bp_pbl_nx
    stx !R_TMP2
    lda !PBUL_X,x : xba : and.w #$00FF : sta !OAM_X
    lda !PBUL_Y,x : xba : and.w #$00FF : dec a : sta !OAM_Y
    lda !PBUL_VX,x : beq .bp_pbu
    lda !PBUL_VY,x : beq .bp_pbr
    lda.w #$0042 : bra .bp_pbt
.bp_pbu:
    lda.w #$0040 : bra .bp_pbt
.bp_pbr:
    lda.w #$0041
.bp_pbt:
    sta !OAM_TILE
    lda.w #$0022 : sta !OAM_ATTR
    stz !OAM_BIG
    jsr OamAdd
    ldx !R_TMP2
.bp_pbl_nx:
    inx : inx : cpx.w #12 : bne .bp_pbl_lp

    ; 8. Enemy Bullets (0..7, 8x8, OBJ Pal 4 = $28)
    ldx.w #$0000
.bp_ebl_lp:
    lda !EBUL_ACT,x : beq .bp_ebl_nx
    stx !R_TMP2
    lda !EBUL_X,x : xba : and.w #$00FF : sta !OAM_X
    lda !EBUL_Y,x : xba : and.w #$00FF : dec a : sta !OAM_Y
    lda !G_FRAME : bit.w #$0004 : beq + : lda.w #$0045 : bra ++ : + : lda.w #$0044 : ++
    sta !OAM_TILE
    lda.w #$0028 : sta !OAM_ATTR
    stz !OAM_BIG
    jsr OamAdd
    ldx !R_TMP2
.bp_ebl_nx:
    inx : inx : cpx.w #16 : bne .bp_ebl_lp

    ; 9. Cosmetic Explosions & Score Sparkles (0..15)
    ldx.w #$0000
.bp_pt_lp:
    lda !PART_TTL,x : beq .bp_pt_nx
    stx !R_TMP2
    lda !PART_X,x : sta !OAM_X
    lda !PART_Y,x : dec a : sta !OAM_Y
    lda !PART_KIND,x
    cmp.w #2 : beq .bp_pt_big
    cmp.w #1 : beq .bp_pt_spk
    ; 8x8 explosion
    lda !PART_TTL,x : cmp.w #8 : bcs .bp_pe0 : cmp.w #4 : bcs .bp_pe1
    lda.w #$0048 : bra .bp_pe_go
.bp_pe0:
    lda.w #$0046 : bra .bp_pe_go
.bp_pe1:
    lda.w #$0047
.bp_pe_go:
    sta !OAM_TILE : lda.w #$002A : sta !OAM_ATTR : stz !OAM_BIG : jsr OamAdd
    bra .bp_pt_dn
.bp_pt_spk:
    lda.w #$0049
    ldy !PART_TTL,x : cpy.w #6 : bcs + : lda.w #$004A : +
    sta !OAM_TILE : lda.w #$0024 : sta !OAM_ATTR : stz !OAM_BIG : jsr OamAdd
    bra .bp_pt_dn
.bp_pt_big:
    lda.w #$000E : sta !OAM_TILE : lda.w #$002A : sta !OAM_ATTR : lda.w #1 : sta !OAM_BIG
    jsr OamAdd
.bp_pt_dn:
    ldx !R_TMP2
.bp_pt_nx:
    inx : inx : cpx.w #32 : bne .bp_pt_lp
    rts

; ============================================================================
; BG1 Arena Theme Builder (4 Dual-Palette Fused Themes: STARS, SKY, GRID, HWY)
; ============================================================================
BuildBg1Map:
    rep #$30
    ldx.w #$0000
    stz !R_ROW
.b1_r:
    stz !R_COL
.b1_c:
    lda !CFG_BG
    beq .b1_stars
    cmp.w #1 : beq .b1_sky
    cmp.w #2 : bne + : jmp .b1_grid : +
    jmp .b1_hwy

.b1_stars:
    lda !R_ROW : asl : clc : adc !R_COL : and.w #$0003 : beq .b1_st_pt
    lda.w #$0000 : jmp .b1_put
.b1_st_pt:
    lda !R_ROW : asl : asl : clc : adc !R_ROW : clc : adc !R_COL : eor !R_ROW : and.w #$001F
    jmp .b1_put

.b1_sky:
    lda !R_ROW
    cmp.w #6  : bcc .b1_sk0
    cmp.w #10 : bcc .b1_sk1
    cmp.w #15 : bcc .b1_sk2
    cmp.w #19 : bcc .b1_sk3
    cmp.w #22 : bcc .b1_sk4
    cmp.w #24 : bcc .b1_sk5
    lda.w #37 : jmp .b1_put
.b1_sk0:
    lda.w #32 : jmp .b1_put
.b1_sk1:
    ; Fluffy 3-tile pixel clouds on row 8!
    lda !R_ROW : cmp.w #8 : bne .b1_sk1p
    lda !R_COL : and.w #$0007
    cmp.w #2 : beq .b1_cl0
    cmp.w #3 : beq .b1_cl1
    cmp.w #4 : beq .b1_cl2
.b1_sk1p:
    lda.w #33 : bra .b1_put
.b1_cl0:
    lda.w #38 : bra .b1_put
.b1_cl1:
    lda.w #39 : bra .b1_put
.b1_cl2:
    lda.w #40 : bra .b1_put
.b1_sk2:
    lda.w #34 : bra .b1_put
.b1_sk3:
    lda.w #35 : bra .b1_put
.b1_sk4:
    lda.w #36 : bra .b1_put
.b1_sk5:
    ; Distant mountain/skyline silhouette
    lda !R_COL : and.w #$0003 : clc : adc.w #42 : bra .b1_put

.b1_grid:
    lda !R_ROW : clc : adc !R_COL : and.w #$001F : clc : adc.w #64 : bra .b1_put

.b1_hwy:
    ; Frogger cyber-highway aligned with LANE_Y = [88 (row 11), 124 (row 15.5), 160 (row 20)]
    lda !R_ROW
    cmp.w #4  : beq .b1_hw_goal
    cmp.w #5  : beq .b1_hw_goal
    cmp.w #9  : bcc .b1_hw_med
    cmp.w #10 : beq .b1_hw_ctop
    cmp.w #13 : beq .b1_hw_dash
    cmp.w #18 : beq .b1_hw_dash
    cmp.w #22 : beq .b1_hw_cbot
    cmp.w #23 : bcs .b1_hw_med
    lda.w #96 : bra .b1_put
.b1_hw_goal:
    lda.w #101 : bra .b1_put
.b1_hw_med:
    lda.w #100 : bra .b1_put
.b1_hw_ctop:
    lda.w #98 : bra .b1_put
.b1_hw_cbot:
    lda.w #99 : bra .b1_put
.b1_hw_dash:
    lda.w #97

.b1_put:
    sta !BG1_MAP_BUF,x
    inx : inx
    inc !R_COL : lda !R_COL : cmp.w #32 : beq + : jmp .b1_c : +
    inc !R_ROW : lda !R_ROW : cmp.w #32 : beq + : jmp .b1_r : +
    rts

; ============================================================================
; BG2 HUD, Art Forge Showcase, 4-Slot Mixer Bar & Code Inspector
; ============================================================================
HudClearAll:
    rep #$30
    ldx.w #$0000
    lda.w #!HUD_WHITE
.hca_lp:
    sta !HUD_MAP,x : inx : inx : cpx.w #1792 : bne .hca_lp
    rts

HudFillRowPanel:
    rep #$30
    asl : asl : asl : asl : asl : asl : tax
    lda.w #(!T_SPACE|!HUD_WHITE)
    ldy.w #32
.hfr_lp:
    sta !HUD_MAP,x : inx : inx : dey : bne .hfr_lp
    rts

HudPutChar:
    and.w #$00FF
    cmp.w #32 : beq .hpc_sp
    sec : sbc.w #32 : ora !R_PAL
    sta !HUD_MAP,x : inx : inx : rts
.hpc_sp:
    lda.w #!T_SPACE : ora !R_PAL
    sta !HUD_MAP,x : inx : inx : rts

HudPutStrRom:
    rep #$30
    ldy.w #$0000
.hps_lp:
    lda (!R_PTR),y : and.w #$00FF : beq .hps_dn
    jsr HudPutChar : iny : brl .hps_lp
.hps_dn:
    rts

HudPutDec2:
    rep #$30
    cmp.w #100 : bcc + : lda.w #99 : +
    ldy.w #$0000
.hd2_t:
    cmp.w #10 : bcc .hd2_o
    sec : sbc.w #10 : iny : bra .hd2_t
.hd2_o:
    pha
    tya : clc : adc.w #('0'-32) : ora !R_PAL : sta !HUD_MAP,x : inx : inx
    pla : clc : adc.w #('0'-32) : ora !R_PAL : sta !HUD_MAP,x : inx : inx
    rts

HudPutDec4:
    rep #$30
    ; Prints 4-digit decimal (0000..9999) of A to !HUD_MAP,X
    ldy.w #$0000
.hd4_th:
    cmp.w #1000 : bcc .hd4_h0 : sec : sbc.w #1000 : iny : bra .hd4_th
.hd4_h0:
    pha : tya : clc : adc.w #('0'-32) : ora !R_PAL : sta !HUD_MAP,x : inx : inx : pla
    ldy.w #$0000
.hd4_hu:
    cmp.w #100 : bcc .hd4_t0 : sec : sbc.w #100 : iny : bra .hd4_hu
.hd4_t0:
    pha : tya : clc : adc.w #('0'-32) : ora !R_PAL : sta !HUD_MAP,x : inx : inx : pla
    jsr HudPutDec2
    rts

; HudPutOpName: Prints 13-char opcode mnemonic for A (0..103) from Bank $01 OpNamesTbl ($01:C000)
HudPutOpName:
    rep #$30
    cmp.w #104 : bcc + : lda.w #103 : +
    asl : asl : asl : asl : sta !R_TMP0
    ldy.w #$0000
.hpo_lp:
    phx
    tya : clc : adc !R_TMP0 : tax
    lda $01C000,x
    plx
    and.w #$00FF : beq .hpo_dn
    jsr HudPutChar
    iny : cpy.w #13 : bne .hpo_lp
.hpo_dn:
    rts

; DrawModalBox: Draws beveled RPG frame rows 3..24, cols 1..30 in !HUD_MAP
DrawModalBox:
    rep #$30
    ldx.w #(3*64+1*2)
    lda.w #(!T_TL|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_HTOP|!HUD_CYAN)
    ldy.w #28
.dmb_t:
    sta !HUD_MAP,x : inx : inx : dey : bne .dmb_t
    lda.w #(!T_TR|!HUD_CYAN) : sta !HUD_MAP,x

    lda.w #4 : sta !R_ROW
.dmb_r:
    lda !R_ROW : asl : asl : asl : asl : asl : asl : clc : adc.w #2 : tax
    lda.w #(!T_VLEFT|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_SPACE|!HUD_WHITE)
    ldy.w #28
.dmb_in:
    sta !HUD_MAP,x : inx : inx : dey : bne .dmb_in
    lda.w #(!T_VRIGHT|!HUD_CYAN) : sta !HUD_MAP,x
    inc !R_ROW : lda !R_ROW : cmp.w #24 : bne .dmb_r

    ldx.w #(24*64+1*2)
    lda.w #(!T_BL|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_HBOT|!HUD_CYAN)
    ldy.w #28
.dmb_b:
    sta !HUD_MAP,x : inx : inx : dey : bne .dmb_b
    lda.w #(!T_BR|!HUD_CYAN) : sta !HUD_MAP,x
    rts

; DrawModalDivider: Draws metallic divider bar at row A
DrawModalDivider:
    rep #$30
    asl : asl : asl : asl : asl : asl : clc : adc.w #2 : tax
    lda.w #(!T_DIV_L|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_DIV_M|!HUD_CYAN)
    ldy.w #28
.dmd_lp:
    sta !HUD_MAP,x : inx : inx : dey : bne .dmd_lp
    lda.w #(!T_DIV_R|!HUD_CYAN) : sta !HUD_MAP,x
    rts

; DrawFourSpriteSlots: Draws 4 beveled blueprint frames at top row A (4 rows tall: A..A+3)
; Slots at cols 5..8 (OAM X=48), 11..14 (X=96), 17..20 (X=144), 23..26 (X=192)
DrawFourSpriteSlots:
    rep #$30
    sta !R_ROW                       ; top border row (e.g. 8 for Forge, 6 for Inspector, 18 for Mixer)
    lda.w #5 : sta !R_COL
    stz !R_TMP3                      ; slot index 0..3
.dfs_lp:
    ; Row 0: TL, T, T, TR
    lda !R_ROW : asl : asl : asl : asl : asl : asl : clc : adc !R_COL : clc : adc !R_COL : tax
    lda.w #(!T_SL_TL|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_SL_T|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_SL_T|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_SL_TR|!HUD_CYAN) : sta !HUD_MAP,x
    ; Row 1: L, IN, IN, R
    lda !R_ROW : inc a : asl : asl : asl : asl : asl : asl : clc : adc !R_COL : clc : adc !R_COL : tax
    lda.w #(!T_SL_L|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_SL_IN|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_SL_IN|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_SL_R|!HUD_CYAN) : sta !HUD_MAP,x
    ; Row 2: L, IN, IN, R
    lda !R_ROW : inc a : inc a : asl : asl : asl : asl : asl : asl : clc : adc !R_COL : clc : adc !R_COL : tax
    lda.w #(!T_SL_L|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_SL_IN|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_SL_IN|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_SL_R|!HUD_CYAN) : sta !HUD_MAP,x
    ; Row 3: BL, B, B, BR
    lda !R_ROW : clc : adc.w #3 : asl : asl : asl : asl : asl : asl : clc : adc !R_COL : clc : adc !R_COL : tax
    lda.w #(!T_SL_BL|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_SL_B|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_SL_B|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_SL_BR|!HUD_CYAN) : sta !HUD_MAP,x

    ; Label below slot (Row 4)
    lda !R_ROW : clc : adc.w #4 : asl : asl : asl : asl : asl : asl : clc : adc !R_COL : clc : adc !R_COL : tax
    lda.w #!HUD_GOLD : sta !R_PAL
    lda !R_TMP3 : asl : tay
    lda SlotLblPtrs,y : sta !R_PTR
    jsr HudPutStrRom

    lda !R_COL : clc : adc.w #6 : sta !R_COL
    inc !R_TMP3 : lda !R_TMP3 : cmp.w #4 : beq + : jmp .dfs_lp : +
    rts

; ============================================================================
; BuildHudFull & BuildHudPlayFast
; ============================================================================
BuildHudFull:
    rep #$30
    jsr HudClearAll
    ; Row 2: metallic rail separator
    ldx.w #(2*64)
    lda.w #(!T_RAIL|!HUD_CYAN)
    ldy.w #32
.bhf_r2:
    sta !HUD_MAP,x : inx : inx : dey : bne .bhf_r2

BuildHudPlayFast:
    rep #$30
    ; Top HUD Bar (Rows 0, 1)
    lda.w #$0000 : jsr HudFillRowPanel
    lda.w #$0001 : jsr HudFillRowPanel

    ; Row 0: [EMBLEM] A+B(+C)  [OOD]  [COIN]00  ♥♥♥♥♥
    ldx.w #(0*64+0*2)
    lda.w #(!T_EMBLEM|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_CYAN : sta !R_PAL
    lda !TEL_GAME_A : asl : tay : lda ShortGamePtrs,y : sta !R_PTR : jsr HudPutStrRom
    lda.w #'+' : jsr HudPutChar
    lda !TEL_GAME_B : asl : tay : lda ShortGamePtrs,y : sta !R_PTR : jsr HudPutStrRom
    lda !TEL_GAME_C : beq .bhf_no_c
    lda.w #'+' : jsr HudPutChar
    lda !TEL_GAME_C : dec a : asl : tay : lda ShortGamePtrs,y : sta !R_PTR : jsr HudPutStrRom
.bhf_no_c:
    ; [OOD] glowing pill at col 16 if TEL_IS_OOD == 1!
    lda !TEL_IS_OOD : beq .bhf_scr
    ldx.w #(0*64+16*2)
    lda.w #!HUD_OOD : sta !R_PAL
    lda.w #StrOodTag : sta !R_PTR : jsr HudPutStrRom

.bhf_scr:
    ; [COIN]00 at col 22
    ldx.w #(0*64+22*2)
    lda.w #(!T_COIN|!HUD_GOLD) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_GOLD : sta !R_PAL
    lda !G_SCORE : jsr HudPutDec2

    ; Glossy Hearts at cols 26..30
    ldx.w #(0*64+26*2)
    ldy.w #$0000
.bhf_hp:
    cpy !CFG_HP_MAX : bcs .bhf_hp_dn
    cpy !G_HP : bcs .bhf_hpe
    lda.w #(!T_HEART_FULL|!HUD_WHITE) : bra .bhf_hps
.bhf_hpe:
    lda.w #(!T_HEART_EMPTY|!HUD_WHITE)
.bhf_hps:
    sta !HUD_MAP,x : inx : inx
    iny : cpy.w #5 : bne .bhf_hp
.bhf_hp_dn:

    ; Row 1: WIN/LOSE banner OR [STAR]GOAL:xx  TWIST  60FPS
    lda !G_STATUS : beq .bhf_r1_ok
    cmp.w #1 : beq .bhf_r1_win
    ldx.w #(1*64+1*2)
    lda.w #!HUD_RED : sta !R_PAL
    lda.w #StrLoseBanner : sta !R_PTR : jsr HudPutStrRom
    brl .bhf_bot
.bhf_r1_win:
    ldx.w #(1*64+1*2)
    lda.w #!HUD_GREEN : sta !R_PAL
    lda.w #StrWinBanner : sta !R_PTR : jsr HudPutStrRom
    brl .bhf_bot

.bhf_r1_ok:
    ldx.w #(1*64+0*2)
    lda.w #(!T_STAR|!HUD_GOLD) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_WHITE : sta !R_PAL
    lda.w #StrGoal : sta !R_PTR : jsr HudPutStrRom
    lda !CFG_GOAL : jsr HudPutDec2

    ldx.w #(1*64+11*2)
    lda.w #!HUD_GOLD : sta !R_PAL
    lda !TEL_TWIST : asl : tay : lda TwistStrPtrs,y : sta !R_PTR : jsr HudPutStrRom

    ldx.w #(1*64+26*2)
    lda.w #!HUD_GREEN : sta !R_PAL
    lda.w #Str60Fps : sta !R_PTR : jsr HudPutStrRom

    ; Bottom Bar (Rows 26, 27)
.bhf_bot:
    lda.w #26 : jsr HudFillRowPanel
    lda.w #27 : jsr HudFillRowPanel

    lda !TEL_STATE : bne + : jmp .bhf_bot_forge : +
    cmp.w #3 : bne + : jmp .bhf_bot_mix : +
    lda !G_RULE_FLASH : bne + : jmp .bhf_bot_ctrl : +
    lda !G_LAST_RULE : cmp.w #104 : bcc + : jmp .bhf_bot_ctrl : +
    ldx.w #(26*64+1*2)
    lda.w #(!T_ARROW|!HUD_GREEN) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_GREEN : sta !R_PAL
    lda.w #StrRuleHit : sta !R_PTR : jsr HudPutStrRom
    lda !G_LAST_RULE : jsr HudPutOpName
    brl .bhf_r27

.bhf_bot_forge:
    ldx.w #(26*64+1*2)
    lda.w #(!T_SPARK|!HUD_GOLD) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_GOLD : sta !R_PAL
    lda.w #StrLlmForge : sta !R_PTR : jsr HudPutStrRom
    brl .bhf_r27

.bhf_bot_mix:
    ldx.w #(26*64+1*2)
    lda.w #(!T_BTN_L|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_BTN_R|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_WHITE : sta !R_PAL
    lda.w #StrMixBtns1 : sta !R_PTR : jsr HudPutStrRom
    lda.w #(!T_BTN_Y|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_OOD : sta !R_PAL
    lda.w #StrMixBtnOod : sta !R_PTR : jsr HudPutStrRom
    lda.w #(!T_BTN_A|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_GREEN : sta !R_PAL
    lda.w #StrMixBtnGo : sta !R_PTR : jsr HudPutStrRom
    brl .bhf_r27

.bhf_bot_ctrl:
    ; (SL)MIX (X)CODE (B)(Y)ACT (ST)RST
    ldx.w #(26*64+1*2)
    lda.w #(!T_BTN_SL|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_CYAN : sta !R_PAL
    lda.w #StrBtnMix : sta !R_PTR : jsr HudPutStrRom

    lda.w #(!T_BTN_X|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_WHITE : sta !R_PAL
    lda.w #StrBtnCode : sta !R_PTR : jsr HudPutStrRom

    lda.w #(!T_BTN_B|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_BTN_Y|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_WHITE : sta !R_PAL
    lda.w #StrBtnAct : sta !R_PTR : jsr HudPutStrRom

    lda.w #(!T_BTN_ST|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_SLATE : sta !R_PAL
    lda.w #StrBtnRst : sta !R_PTR : jsr HudPutStrRom

.bhf_r27:
    ldx.w #(27*64+1*2)
    lda.w #(!T_SPARK|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_SLATE : sta !R_PAL
    lda.w #StrBrand : sta !R_PTR : jsr HudPutStrRom
    ldx.w #(27*64+26*2)
    lda.w #'#' : jsr HudPutChar
    lda !TEL_PROMPT_IDX : jsr HudPutDec4

    ; State-specific modal overlays (only when called via BuildHudFull, skipped in PlayFast!)
    lda !TEL_STATE
    beq .draw_forge_modal
    cmp.w #2 : bne + : jmp .draw_insp_modal : +
    cmp.w #3 : bne + : jmp .draw_mixer_modal : +
    rts

; ---- STATE 0 MODAL: Live SuperFX AI Art Forge + Bytecode Stream ----
.draw_forge_modal:
    jsr DrawModalBox
    lda.w #6 : jsr DrawModalDivider
    lda.w #14 : jsr DrawModalDivider

    ; Row 4: Title + [OOD MASHUP] badge
    ldx.w #(4*64+2*2)
    lda.w #(!T_SPARK|!HUD_GOLD) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_GOLD : sta !R_PAL
    lda.w #StrForgeHdr : sta !R_PTR : jsr HudPutStrRom
    lda !TEL_IS_OOD : beq .dfm_r5
    ldx.w #(4*64+24*2)
    lda.w #!HUD_OOD : sta !R_PAL
    lda.w #StrOodTag : sta !R_PTR : jsr HudPutStrRom

.dfm_r5:
    ; Row 5: Progress bar (18 cells) + tok/56
    ldx.w #(5*64+3*2)
    lda.w #(!T_PB_L|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    ; filled = proglen >> 2 (0..14)
    lda !TEL_PROGLEN : lsr a : lsr a : sta !R_TMP0
    ldy.w #$0000
.dfm_pb:
    cpy !R_TMP0 : bcs .dfm_pbe
    lda.w #(!T_BAR_FULL|!HUD_GREEN) : bra .dfm_pbs
.dfm_pbe:
    lda.w #(!T_BAR_EMPTY|!HUD_SLATE)
.dfm_pbs:
    sta !HUD_MAP,x : inx : inx
    iny : cpy.w #14 : bne .dfm_pb
    lda.w #(!T_PB_R|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_WHITE : sta !R_PAL
    lda !TEL_PROGLEN : jsr HudPutDec2
    lda.w #'/' : jsr HudPutChar
    lda.w #56 : jsr HudPutDec2

    ; Rows 7..13: AI Art Forge 4 Glowing Sprite Showcase Slots!
    ldx.w #(7*64+3*2)
    lda.w #!HUD_CYAN : sta !R_PAL
    lda.w #StrArtForgeSub : sta !R_PTR : jsr HudPutStrRom
    lda.w #8 : jsr DrawFourSpriteSlots

    ; Rows 15..23: Live 2-Column Bytecode Stream (shows latest 18 opcodes!)
    lda !TEL_PROGLEN : cmp.w #19 : bcc .dfm_s0
    sec : sbc.w #18 : sta !R_TMP3    ; start idx
    bra .dfm_code
.dfm_s0:
    stz !R_TMP3
.dfm_code:
    lda.w #15 : sta !R_ROW
    stz !R_TMP2                      ; count 0..17
.dfm_cl:
    lda !R_TMP3 : clc : adc !R_TMP2 : cmp !TEL_PROGLEN : bcs .dfm_dn
    pha
    ; Row = 15 + (count >> 1), Col = 2 if even else 16
    lda !R_TMP2 : lsr a : clc : adc.w #15 : asl : asl : asl : asl : asl : asl : sta !R_TMP1
    lda !R_TMP2 : bit.w #$0001 : beq + : lda.w #32 : bra ++ : + : lda.w #4 : ++
    clc : adc !R_TMP1 : tay
    pla : tax
    lda !SRAM_PROG_BUF,x : and.w #$00FF : pha
    tyx
    cmp.w #60 : bcc .dfm_cart
    beq .dfm_cdone
    lda.w #!HUD_GREEN : bra .dfm_cpal
.dfm_cart:
    lda.w #!HUD_CYAN : bra .dfm_cpal
.dfm_cdone:
    lda.w #!HUD_GOLD
.dfm_cpal:
    sta !R_PAL
    pla : jsr HudPutOpName
    inc !R_TMP2 : lda !R_TMP2 : cmp.w #18 : bne .dfm_cl
.dfm_dn:
    rts

; ---- STATE 2 MODAL: X-Pause Code + Fused Art Inspector ----
.draw_insp_modal:
    jsr DrawModalBox
    lda.w #11 : jsr DrawModalDivider

    ; Row 4: Title + [OOD] + Token Count
    ldx.w #(4*64+2*2)
    lda.w #(!T_SPARK|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_CYAN : sta !R_PAL
    lda.w #StrInspHdr : sta !R_PTR : jsr HudPutStrRom
    lda !TEL_IS_OOD : beq .dim_slots
    ldx.w #(4*64+24*2)
    lda.w #!HUD_OOD : sta !R_PAL
    lda.w #StrOodTag : sta !R_PTR : jsr HudPutStrRom

.dim_slots:
    ; Rows 6..10: 4 AI-Forged 16x16 Sprites in glowing beveled slots!
    lda.w #6 : jsr DrawFourSpriteSlots

    ; Rows 12..23: 2-Column Syntax-Colored Bytecode (24 opcodes; prefers Part 2 + latest!)
    ; Show from first Part 2 opcode if prog_len > 24, else from 0
    stz !R_TMP3
    lda !TEL_PROGLEN : cmp.w #25 : bcc .dim_code
    ; Find ART_DONE (60) or start at proglen - 24
    sec : sbc.w #24 : sta !R_TMP3
.dim_code:
    stz !R_TMP2
.dim_cl:
    lda !R_TMP3 : clc : adc !R_TMP2 : cmp !TEL_PROGLEN : bcc + : jmp .dim_dn : +
    pha
    lda !R_TMP2 : lsr a : clc : adc.w #12 : asl : asl : asl : asl : asl : asl : sta !R_TMP1
    lda !R_TMP2 : bit.w #$0001 : beq + : lda.w #32 : bra ++ : + : lda.w #4 : ++
    clc : adc !R_TMP1 : tay
    pla : tax
    lda !SRAM_PROG_BUF,x : and.w #$00FF : sta !R_TMP0
    tyx
    ; Check if this rule fired (bit in !G_RULE_SEEN)
    and.w #$0007 : asl a : tay : lda BitMaskTbl,y : sta !R_TMP1
    lda !R_TMP0 : lsr a : lsr a : lsr a : tay
    sep #$20 : lda !G_RULE_SEEN,y : rep #$20
    and.w #$00FF : and !R_TMP1 : beq .dim_unfired
    lda.w #(!T_ARROW|!HUD_GREEN) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_GREEN : sta !R_PAL
    bra .dim_put
.dim_unfired:
    lda.w #(!T_SPACE|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda !R_TMP0 : cmp.w #60 : bcc .dim_ca : beq .dim_cg
    lda.w #!HUD_WHITE : bra .dim_sp
.dim_ca:
    lda.w #!HUD_CYAN : bra .dim_sp
.dim_cg:
    lda.w #!HUD_GOLD
.dim_sp:
    sta !R_PAL
.dim_put:
    lda !R_TMP0 : jsr HudPutOpName
    inc !R_TMP2 : lda !R_TMP2 : cmp.w #24 : beq + : jmp .dim_cl : +
.dim_dn:
    rts

; ---- STATE 3 MODAL: 4-Slot Game Mixer Selector Bar ----
.draw_mixer_modal:
    jsr DrawModalBox
    lda.w #6  : jsr DrawModalDivider
    lda.w #16 : jsr DrawModalDivider

    ; Row 4: Title + Live [OOD MASHUP] badge for PENDING SEL_*!
    ldx.w #(4*64+2*2)
    lda.w #(!T_EMBLEM|!HUD_GOLD) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_GOLD : sta !R_PAL
    lda.w #StrMixerHdr : sta !R_PTR : jsr HudPutStrRom

    ; Compute pending prompt_idx & check OOD_MASK live!
    lda !SEL_GAME_B : sta !R_TMP1
    lda !SEL_GAME_C : sta !R_TMP2
    lda !SEL_TWIST  : sta !R_TMP3
    lda !SEL_GAME_A : jsr CalcPromptIdx
    pha
    jsr CheckOodMask : beq .dmm_trn
    ldx.w #(4*64+24*2)
    lda.w #!HUD_OOD : sta !R_PAL
    lda.w #StrOodTag : sta !R_PTR : jsr HudPutStrRom
    bra .dmm_r5
.dmm_trn:
    ldx.w #(4*64+22*2)
    lda.w #!HUD_SLATE : sta !R_PAL
    lda.w #StrTrainTag : sta !R_PTR : jsr HudPutStrRom

.dmm_r5:
    ; Row 5: Formula #xxxx / 1008
    ldx.w #(5*64+3*2)
    lda.w #!HUD_SLATE : sta !R_PAL
    lda.w #StrComboId : sta !R_PTR : jsr HudPutStrRom
    pla : jsr HudPutDec4
    lda.w #StrOf1008 : sta !R_PTR : jsr HudPutStrRom

    ; Rows 8..14: 4 Interactive Slots with ▲/▼ highlight on active SEL_SLOT!
    ; Slot 0: GAME A (Row 8)
    lda.w #0 : ldy.w #8  : jsr DrawMixerSlotRow
    ; Slot 1: GAME B (Row 10)
    lda.w #1 : ldy.w #10 : jsr DrawMixerSlotRow
    ; Slot 2: GAME C (Row 12)
    lda.w #2 : ldy.w #12 : jsr DrawMixerSlotRow
    ; Slot 3: TWIST  (Row 14)
    lda.w #3 : ldy.w #14 : jsr DrawMixerSlotRow

    ; Rows 18..22: Current 4 Forged Sprites Showcase!
    lda.w #18 : jsr DrawFourSpriteSlots
    rts

; DrawMixerSlotRow: A = slot (0..3), Y = screen row
DrawMixerSlotRow:
    rep #$30
    sta !R_TMP0                      ; slot 0..3
    tya : asl : asl : asl : asl : asl : asl : clc : adc.w #(3*2) : tax
    ; Highlight active cursor slot in bright GOLD with ▶ & ▲▼!
    lda !R_TMP0 : cmp !SEL_SLOT : bne .dms_dim
    lda.w #(!T_ARROW|!HUD_GREEN) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_GOLD : sta !R_PAL
    bra .dms_lbl
.dms_dim:
    lda.w #(!T_SPACE|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_SLATE : sta !R_PAL
.dms_lbl:
    lda !R_TMP0 : asl : tay : lda MixSlotLblPtrs,y : sta !R_PTR
    jsr HudPutStrRom

    ; Value string
    lda !R_TMP0 : cmp !SEL_SLOT : bne +
    lda.w #(!T_UP_ARR|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_CYAN : sta !R_PAL : bra .dms_val
+   lda.w #(!T_SPACE|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_WHITE : sta !R_PAL
.dms_val:
    lda !R_TMP0
    beq .dms_va
    cmp.w #1 : beq .dms_vb
    cmp.w #2 : beq .dms_vc
    ; Slot 3: TWIST
    lda !SEL_TWIST : asl : tay : lda TwistStrPtrs,y : sta !R_PTR : bra .dms_pv
.dms_va:
    lda !SEL_GAME_A : asl : tay : lda FullGamePtrs,y : sta !R_PTR : bra .dms_pv
.dms_vb:
    lda !SEL_GAME_B : asl : tay : lda FullGamePtrs,y : sta !R_PTR : bra .dms_pv
.dms_vc:
    lda !SEL_GAME_C : asl : tay : lda FullGameCPtrs,y : sta !R_PTR
.dms_pv:
    jsr HudPutStrRom
    lda !R_TMP0 : cmp !SEL_SLOT : bne .dms_ret
    lda.w #(!T_DN_ARR|!HUD_CYAN) : sta !HUD_MAP,x
.dms_ret:
    rts

; ============================================================================
; VBlank DMA Routines
; ============================================================================
DmaOamShadow:
    sep #$20
    stz $2102 : stz $2103
    rep #$20
    lda.w #$0400 : sta $4300
    lda.w #!OAM_LO : sta $4302
    lda.w #544 : sta $4305
    sep #$20
    lda.b #$7E : sta $4304
    lda.b #$01 : sta $420B
    rep #$20
    rts

DmaBg1Map:
    sep #$20
    lda.b #$80 : sta $2115
    rep #$20
    lda.w #$6000 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(!BG1_MAP_BUF&$FFFF) : sta $4302
    lda.w #2048 : sta $4305
    sep #$20
    lda.b #$7E : sta $4304
    lda.b #$01 : sta $420B
    rep #$20
    rts

DmaHudMap:
    sep #$20
    lda.b #$80 : sta $2115
    rep #$20
    lda.w #$6800 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(!HUD_MAP&$FFFF) : sta $4302
    lda.w #1792 : sta $4305
    sep #$20
    lda.b #$7E : sta $4304
    lda.b #$01 : sta $420B
    rep #$20
    rts

; Fast VBlank HUD update (Top 2 rows = 128 B + Bottom 2 rows = 128 B -> zero tearing!)
DmaHudBarsFast:
    sep #$20
    lda.b #$80 : sta $2115
    lda.b #$7E : sta $4304
    rep #$20
    lda.w #$1801 : sta $4300
    lda.w #$6800 : sta $2116
    lda.w #(!HUD_MAP&$FFFF) : sta $4302
    lda.w #128 : sta $4305
    sep #$20 : lda.b #$01 : sta $420B : rep #$20

    lda.w #($6800+26*32) : sta $2116
    lda.w #((!HUD_MAP+26*64)&$FFFF) : sta $4302
    lda.w #128 : sta $4305
    sep #$20 : lda.b #$01 : sta $420B : rep #$20
    rts

; ============================================================================
; String Tables (Bank $00)
; ============================================================================
ShortGamePtrs:
    dw S_SPC, S_FLP, S_BRK, S_SNK, S_FRG, S_AST
S_SPC: db "SPC",0
S_FLP: db "FLP",0
S_BRK: db "BRK",0
S_SNK: db "SNK",0
S_FRG: db "FRG",0
S_AST: db "AST",0

FullGamePtrs:
    dw F_SPC, F_FLP, F_BRK, F_SNK, F_FRG, F_AST
FullGameCPtrs:
    dw F_NON, F_SPC, F_FLP, F_BRK, F_SNK, F_FRG, F_AST
F_NON: db "NONE    ",0
F_SPC: db "SPACE   ",0
F_FLP: db "FLAPPY  ",0
F_BRK: db "BRICK   ",0
F_SNK: db "SNAKE   ",0
F_FRG: db "FROGGER ",0
F_AST: db "ASTEROID",0

TwistStrPtrs:
    dw T_CLS, T_LGV, T_TRB, T_CHS
T_CLS: db "CLASSIC ",0
T_LGV: db "LOW-GRAV",0
T_TRB: db "TURBO   ",0
T_CHS: db "CHAOS   ",0

SlotLblPtrs:
    dw SL_HERO, SL_ENMY, SL_HZRD, SL_ITEM
SL_HERO: db "HERO",0
SL_ENMY: db "ENMY",0
SL_HZRD: db "HZRD",0
SL_ITEM: db "ITEM",0

MixSlotLblPtrs:
    dw ML_A, ML_B, ML_C, ML_T
ML_A: db "GAME A: ",0
ML_B: db "GAME B: ",0
ML_C: db "GAME C: ",0
ML_T: db "TWIST : ",0

StrOodTag:     db "[OOD]",0
StrOodFull:    db "[OOD MASHUP]",0
StrTrainTag:   db "[TRAIN]",0
StrGoal:       db "GOAL:",0
Str60Fps:      db "60FPS",0
StrWinBanner:  db "CLEAR! (A)REMIX (SL)MIXER",0
StrLoseBanner: db "RETRY! (ST)AGAIN (SL)MIX ",0
StrRuleHit:    db "RULE: ",0
StrLlmForge:   db "SUPERFX FORGING ART+CODE",0
StrBtnMix:     db "MIX ",0
StrBtnCode:    db "CODE ",0
StrBtnAct:     db "ACT ",0
StrBtnRst:     db "RST",0
StrMixBtns1:   db "SLOT ",0
StrMixBtnOod:  db "OOD ",0
StrMixBtnGo:   db "MIX!",0
StrBrand:      db "FX2 AI GAME MIXER",0
StrForgeHdr:   db "AI ART FORGE + CODE",0
StrArtForgeSub: db "LIVE 4BPP FUSED SPRITES:",0
StrInspHdr:    db "FUSED ART + CODE",0
StrMixerHdr:   db "4-SLOT GAME MIXER",0
StrComboId:    db "MASHUP #",0
StrOf1008:     db " / 1008",0
