; ============================================================================
; Mode 1 Graphics, OAM Hardware Sprites, BG1 Arena Themes, BG2 HUD &
; X-Pause AI Code Inspector Overlay
; ============================================================================

; ---- WRAM Buffers (defined in defs.inc; HUD_MAP & BG1_MAP_BUF in $7E:2000+!) ----

; Render scratch in DP ($50..$6F)
!OAM_IDX        = $50    ; next OAM slot 0..127
!OAM_X          = $52
!OAM_Y          = $54
!OAM_TILE       = $56
!OAM_ATTR       = $58
!OAM_BIG        = $5A
!R_ROW          = $5C
!R_COL          = $5E
!R_PAL          = $60    ; BG2 tilemap palette+priority word ($2400/$2800/$2C00/$3000/$3400/$3800)
!R_PTR          = $62
!R_TMP0         = $64
!R_TMP1         = $66
!R_TMP2         = $68
!BG1_SCRX       = $6A    ; uint16 smooth BG1 scroll X (subpixel >> 1)
!BG1_SCRY       = $6C    ; uint16 smooth BG1 scroll Y (subpixel >> 1)
!PAL_UPLOAD_REQ = $6E    ; 1 = upload CFG_PAL CGRAM + rebuild BG1 on next VBlank

; BG2 Tilemap Attribute Words (Priority 1 = $2000 | Palette << 10)
!HUD_WHITE      = $2400  ; BG Pal 1
!HUD_GOLD       = $2800  ; BG Pal 2
!HUD_GREEN      = $2C00  ; BG Pal 3 (Active/Triggered Rule Highlight!)
!HUD_CYAN       = $3000  ; BG Pal 4
!HUD_SLATE      = $3400  ; BG Pal 5
!HUD_RED        = $3800  ; BG Pal 6

; HUD Chrome Tile Indices (gen_sprites.py, 96 tiles = 3,072 B)
!T_TRANS        = $0000  ; Transparent space
!T_SPACE        = $0040  ; Solid dark HUD panel space
!T_HTOP         = $0041  ; Double-line beveled modal top border
!T_HBOT         = $0042  ; Double-line beveled modal bottom border
!T_VLEFT        = $0043  ; Double-line beveled modal left border
!T_VRIGHT       = $0044  ; Double-line beveled modal right border
!T_TL           = $0045  ; Rounded beveled modal TL corner w/ gold rivet
!T_TR           = $0046  ; Rounded beveled modal TR corner
!T_BL           = $0047  ; Rounded beveled modal BL corner
!T_BR           = $0048  ; Rounded beveled modal BR corner
!T_HEART_FULL   = $0049  ; Glossy 16-bit crimson heart
!T_HEART_EMPTY  = $004A  ; Recessed empty heart socket
!T_STAR         = $004B  ; Gold trophy / goal star
!T_ARROW        = $004C  ; Glowing emerald trigger arrow
!T_BAR_EMPTY    = $004D  ; Beveled progress bar empty cell
!T_BAR_FULL     = $004E  ; Beveled progress bar lit cell
!T_RAIL         = $004F  ; 3px beveled metallic top HUD rail
!T_DIV_L        = $0050  ; Modal horizontal divider left T-joint
!T_DIV_M        = $0051  ; Modal horizontal divider middle bar
!T_DIV_R        = $0052  ; Modal horizontal divider right T-joint
!T_HDR_FILL     = $0053  ; Shaded elevated header fill accent
!T_EMBLEM       = $0054  ; Mini arcade ship emblem
!T_CLOCK        = $0055  ; Mini stopwatch / clock icon
!T_SPARK        = $0056  ; Mini SuperFX AI Spark emblem
!T_BTN_A        = $0057  ; SNES (A) crimson button cap
!T_BTN_B        = $0058  ; SNES (B) amber-gold button cap
!T_BTN_X        = $0059  ; SNES (X) cobalt-blue button cap
!T_BTN_L        = $005A  ; SNES (L) brushed silver shoulder cap
!T_BTN_R        = $005B  ; SNES (R) brushed silver shoulder cap
!T_BTN_ST       = $005C  ; SNES (ST) start pill cap
!T_PB_L         = $005D  ; Progress bar left rounded cap
!T_PB_R         = $005E  ; Progress bar right rounded cap
!T_COIN         = $005F  ; Mini gold coin / score badge icon

; ============================================================================
; OAM Helpers & BuildOamFrame
; ============================================================================
OamClear:
    rep #$30
    stz !OAM_IDX
    ; Set all 128 sprites Y = $F0 (offscreen)
    sep #$20
    lda.b #$F0
    ldx.w #$0001
.oc_lp:
    sta !OAM_LO,x
    inx : inx : inx : inx
    cpx.w #512
    bcc .oc_lp
    ; Zero 32-byte OAM high table
    rep #$20
    ldx.w #$0000
.oc_hi:
    stz !OAM_HI,x
    inx : inx
    cpx.w #32
    bne .oc_hi
    rts

OamHiBitTbl:
    db $02, $08, $20, $80

; OamAdd: Adds sprite using !OAM_X, !OAM_Y, !OAM_TILE, !OAM_ATTR, !OAM_BIG
OamAdd:
    rep #$30
    lda !OAM_IDX
    cmp.w #128
    bcc .oa_ok
    rts
.oa_ok:
    asl : asl : tax          ; slot * 4
    sep #$20
    lda !OAM_X    : sta !OAM_LO+0,x
    lda !OAM_Y    : sta !OAM_LO+1,x
    lda !OAM_TILE : sta !OAM_LO+2,x
    lda !OAM_ATTR : sta !OAM_LO+3,x
    rep #$20
    lda !OAM_BIG
    beq .oa_done
    ; Set size bit in OAM_HI[slot >> 2] |= OamHiBitTbl[slot & 3]
    lda !OAM_IDX : and.w #$0003 : tay
    lda !OAM_IDX : lsr : lsr : tax
    sep #$20
    lda !OAM_HI,x
    ora OamHiBitTbl,y
    sta !OAM_HI,x
    rep #$20
.oa_done:
    inc !OAM_IDX
    rts

; BuildOamFrame: Populates OAM shadow buffer from live Engine B state + VFX
BuildOamFrame:
    rep #$30
    jsr OamClear

    ; Hide all game sprites during LLM code generation (STATE == 0)
    lda !TEL_STATE
    beq + : jmp .bof_draw : +
    rts

.bof_draw:
    ; 1. Player Sprite (16x16, OBJ Pal 0, Priority 2 = $20)
    ; Blink during invulnerability frames
    lda !G_INVULN : bit.w #$0004 : beq + : jmp .bof_ents : +
    lda !G_PX : xba : and.w #$00FF : sta !OAM_X
    lda !G_PY : xba : and.w #$00FF : dec a : sta !OAM_Y  ; SNES OAM Y is Y-1!
    lda !CFG_PLAYER_SPR : asl a
    sta !R_TMP0
    lda !G_FRAME : bit.w #$0008 : beq + : lda !R_TMP0 : clc : adc.w #$0020 : sta !R_TMP0 : +
    lda !R_TMP0 : sta !OAM_TILE
    lda.w #$0020 : sta !OAM_ATTR               ; Priority 2, OBJ Pal 0
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd

    ; Optional active Shield bubble around Player!
    lda !G_SHLD_TMR : bne + : jmp .bof_ents : +
    lda !G_PX : xba : and.w #$00FF : sta !OAM_X
    lda !G_PY : xba : and.w #$00FF : dec a : sta !OAM_Y
    lda !G_FRAME : bit.w #$0004 : beq + : lda.w #$0028 : brl ++ : + : lda.w #$0008 : ++
    sta !OAM_TILE
    lda.w #$002A : sta !OAM_ATTR               ; Priority 2, OBJ Pal 5 (cyan glow)
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd

    ; 2. Active Entities (0..15, 16x16)
.bof_ents:
    ldx.w #$0000
.bof_e_lp:
    lda !ENT_ACTIVE,x : bne + : jmp .bof_e_nx : +
    stx !R_TMP2
    lda !ENT_X,x : xba : and.w #$00FF : sta !OAM_X
    lda !ENT_Y,x : xba : and.w #$00FF : dec a : sta !OAM_Y
    lda !ENT_CLS,x : beq + : ldy.w #!EC_STRIDE : brl ++ : + : ldy.w #$0000 : ++
    ; Tile = $40 + ec.spr * 2 (+ $20 anim frame 1)
    lda !EC_SPR,y : asl a : clc : adc.w #$0040 : sta !R_TMP0
    lda !G_FRAME : clc : adc !R_TMP2 : bit.w #$0008 : beq +
    lda !R_TMP0 : clc : adc.w #$0020 : sta !R_TMP0 : +
    lda !R_TMP0 : sta !OAM_TILE

    ; Pick vivid OBJ palette by sprite class / role
    lda !EC_SPR,y
    cmp.w #$0004 : bne + : jmp .bof_pal_gem : +            ; SPR_GEM -> Pal 3
    lda !EC_ON_TOUCH,y : cmp.w #$0001 : bne + : jmp .bof_pal_gem : +  ; Collectible -> Pal 3
    lda !EC_SPR,y
    cmp.w #$0001 : bne + : jmp .bof_pal_haz : +            ; METEOR -> Pal 4
    cmp.w #$0005 : bne + : jmp .bof_pal_haz : +            ; BLOCK -> Pal 4
    cmp.w #$0006 : bne + : jmp .bof_pal_haz : +            ; SPIKE -> Pal 4
    lda !ENT_CLS,x : beq + : jmp .bof_pal_eb : +
    lda.w #$0022 : brl .bof_e_attr             ; Pal 1 (crimson)
.bof_pal_eb:
    lda.w #$0024 : brl .bof_e_attr             ; Pal 2 (lime)
.bof_pal_gem:
    lda.w #$0026 : brl .bof_e_attr             ; Pal 3 (emerald/gold)
.bof_pal_haz:
    lda.w #$0028                               ; Pal 4 (volcanic steel)
.bof_e_attr:
    sta !OAM_ATTR
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd
    ldx !R_TMP2
.bof_e_nx:
    inx : inx : cpx.w #32 : beq + : jmp .bof_e_lp : +

    ; 3. Player Bullets (0..7, 8x8, OBJ Pal 5 = $2A)
    ldx.w #$0000
.bof_pb_lp:
    lda !PBUL_ACTIVE,x : bne + : jmp .bof_pb_nx : +
    stx !R_TMP2
    lda !PBUL_X,x : xba : and.w #$00FF : sta !OAM_X
    lda !PBUL_Y,x : xba : and.w #$00FF : dec a : sta !OAM_Y
    lda !PBUL_VX,x : bne + : jmp .bof_pb_up : +
    lda !PBUL_VY,x : bne + : jmp .bof_pb_rt : +
    lda.w #$0082 : brl .bof_pb_t               ; aimed orb
.bof_pb_up:
    lda.w #$0080 : brl .bof_pb_t               ; vertical laser
.bof_pb_rt:
    lda.w #$0081                               ; horizontal laser
.bof_pb_t:
    sta !OAM_TILE
    lda.w #$002A : sta !OAM_ATTR
    stz !OAM_BIG
    jsr OamAdd
    ldx !R_TMP2
.bof_pb_nx:
    inx : inx : cpx.w #16 : beq + : jmp .bof_pb_lp : +

    ; 4. Enemy Bullets (0..11, 8x8, OBJ Pal 6 = $2C)
    ldx.w #$0000
.bof_eb_lp:
    lda !EBUL_ACTIVE,x : bne + : jmp .bof_eb_nx : +
    stx !R_TMP2
    lda !EBUL_X,x : xba : and.w #$00FF : sta !OAM_X
    lda !EBUL_Y,x : xba : and.w #$00FF : dec a : sta !OAM_Y
    lda !G_FRAME : bit.w #$0004 : beq + : lda.w #$0085 : brl ++ : + : lda.w #$0084 : ++
    sta !OAM_TILE
    lda.w #$002C : sta !OAM_ATTR
    stz !OAM_BIG
    jsr OamAdd
    ldx !R_TMP2
.bof_eb_nx:
    inx : inx : cpx.w #24 : beq + : jmp .bof_eb_lp : +

    ; 5. Cosmetic Explosions & Score Sparkles (0..15)
    ldx.w #$0000
.bof_pt_lp:
    lda !PART_TTL,x : bne + : jmp .bof_pt_nx : +
    stx !R_TMP2
    lda !PART_X,x : sta !OAM_X
    lda !PART_Y,x : dec a : sta !OAM_Y
    lda !PART_KIND,x
    cmp.w #$0002 : bne + : jmp .bof_pt_big : +
    cmp.w #$0001 : bne + : jmp .bof_pt_spk : +
    ; Normal explosion (8x8)
    lda !PART_TTL,x : cmp.w #8 : bcc + : jmp .bof_pe0 : +
    cmp.w #4 : bcc + : jmp .bof_pe1 : +
    lda.w #$008A : brl .bof_pe_go
.bof_pe0:
    lda.w #$0088 : brl .bof_pe_go
.bof_pe1:
    lda.w #$0089
.bof_pe_go:
    sta !OAM_TILE
    lda.w #$002E : sta !OAM_ATTR               ; Pal 7 (fire)
    stz !OAM_BIG
    jsr OamAdd
    brl .bof_pt_done
.bof_pt_spk:
    lda.w #$008B
    ldy !PART_TTL,x : cpy.w #6 : bcs + : lda.w #$008C : +
    sta !OAM_TILE
    lda.w #$0026 : sta !OAM_ATTR               ; Pal 3 (gold/emerald sparkle)
    stz !OAM_BIG
    jsr OamAdd
    brl .bof_pt_done
.bof_pt_big:
    lda.w #$000A
    ldy !PART_TTL,x : cpy.w #6 : bcs + : lda.w #$002A : +
    sta !OAM_TILE
    lda.w #$002E : sta !OAM_ATTR
    lda.w #$0001 : sta !OAM_BIG
    jsr OamAdd
.bof_pt_done:
    ldx !R_TMP2
.bof_pt_nx:
    inx : inx : cpx.w #32 : beq + : jmp .bof_pt_lp : +
    rts

; ============================================================================
; BG1 Arena Theme Builder & Theme Palette Upload
; ============================================================================
BuildBg1MapClean:
    rep #$30
    lda !CFG_BG : asl : asl : asl : asl : sta !R_TMP0
    ldx.w #$0000               ; word byte offset 0..2046 into !BG1_MAP_BUF
    stz !R_ROW
.b1_r:
    stz !R_COL
.b1_c:
    lda !CFG_CTRL : cmp.w #$0002 : bne .b1_n
    lda !R_ROW : cmp.w #26 : bne .b1_n
    lda !R_COL : and.w #$0001 : clc : adc.w #96
    brl .b1_st
.b1_n:
    lda !CFG_BG : cmp.w #$0002 : bne .b1_h
    ; BG_SUNSET layered sky/horizon
    lda !R_ROW
    cmp.w #11 : bcc .b1_sky
    cmp.w #15 : bcc .b1_s1
    cmp.w #19 : bcc .b1_s2
    cmp.w #22 : bcc .b1_s3
    lda.w #37 : brl .b1_st
.b1_sky:
    lda !R_COL : clc : adc !R_ROW : and.w #$0007 : beq + : lda.w #32 : brl .b1_st : + : lda.w #33 : brl .b1_st
.b1_s1:
    lda.w #34 : brl .b1_st
.b1_s2:
    lda.w #35 : brl .b1_st
.b1_s3:
    lda.w #36 : brl .b1_st
.b1_h:
    ; For BG_STARS (0), keep 50% tiles pure dark space (tile 0) so stars twinkle cleanly!
    lda !CFG_BG : bne .b1_h2
    lda !R_ROW : asl : clc : adc !R_COL : and.w #$0003 : beq .b1_h2
    lda.w #$0000 : brl .b1_st
.b1_h2:
    lda !R_ROW : asl : asl : clc : adc !R_ROW  ; row*5
    clc : adc !R_COL : clc : adc !R_COL : clc : adc !R_COL ; + col*3
    eor !R_ROW
    and.w #$000F
    clc : adc !R_TMP0
.b1_st:
    sta !BG1_MAP_BUF,x
    inx : inx
    inc !R_COL : lda !R_COL : cmp.w #32 : beq + : jmp .b1_c : +
    inc !R_ROW : lda !R_ROW : cmp.w #32 : beq + : jmp .b1_r : +
    rts

DmaBg1Map:
    sep #$20
    lda.b #$80 : sta $2115
    rep #$20
    lda.w #$6000 : sta $2116   ; VRAM $6000 (BG1 tilemap)
    lda.w #$1801 : sta $4300
    lda.w #(!BG1_MAP_BUF&$FFFF) : sta $4302
    lda.w #2048 : sta $4305
    sep #$20
    lda.b #$7E : sta $4304
    lda.b #$01 : sta $420B
    rep #$20
    rts

; Upload active CFG_PAL 256-color CGRAM palette (512 B from Bank $01 PalettesData)
UploadThemePalette:
    sep #$20
    stz $2121
    rep #$20
    lda !CFG_PAL
    cmp.w #6 : bcc + : lda.w #$0000 : +
    xba : asl a              ; pal * 512
    clc : adc.w #(PalettesData&$FFFF)
    sta $4302
    lda.w #$2200 : sta $4300
    lda.w #512 : sta $4305
    sep #$20
    lda.b #$01 : sta $4304
    lda.b #$01 : sta $420B
    rep #$20
    rts

; ============================================================================
; BG2 HUD & Modal Drawing Helpers (writes into !HUD_MAP $7E:2000, 32x28)
; ============================================================================
HudClearAll:
    rep #$30
    ldx.w #$0000
    lda.w #!HUD_WHITE          ; tile 0 (transparent!)
.hca_lp:
    sta !HUD_MAP,x
    inx : inx
    cpx.w #1792
    bne .hca_lp
    rts

; FillRowPanel: Fill row A (0..27) with solid dark space (!T_SPACE | !HUD_WHITE)
HudFillRowPanel:
    rep #$30
    asl : asl : asl : asl : asl : asl : tax  ; row * 64
    lda.w #(!T_SPACE|!HUD_WHITE)
    ldy.w #32
.hfr_lp:
    sta !HUD_MAP,x
    inx : inx
    dey : bne .hfr_lp
    rts

; PutCharAt: X = byte offset in !HUD_MAP (row*64 + col*2), A = ASCII (32..95), !R_PAL = pal word
; Advances X += 2!
HudPutChar:
    and.w #$00FF
    cmp.w #32 : beq .hpc_sp
    sec : sbc.w #32
    ora !R_PAL
    sta !HUD_MAP,x
    inx : inx
    rts
.hpc_sp:
    lda.w #!T_SPACE : ora !R_PAL
    sta !HUD_MAP,x
    inx : inx
    rts

; HudPutStrRom: Prints null-terminated ASCII string in Bank $00 at !R_PTR to !HUD_MAP,X
HudPutStrRom:
    rep #$30
    ldy.w #$0000
.hps_lp:
    lda (!R_PTR),y
    and.w #$00FF
    beq .hps_dn
    jsr HudPutChar
    iny
    brl .hps_lp
.hps_dn:
    rts

; HudPutDec2: Prints 2-digit decimal (00..99) of A to !HUD_MAP,X
HudPutDec2:
    rep #$30
    cmp.w #100 : bcc + : lda.w #99 : +
    ldy.w #$0000
.hd2_tens:
    cmp.w #10 : bcc .hd2_out
    sec : sbc.w #10
    iny
    brl .hd2_tens
.hd2_out:
    pha
    tya : clc : adc.w #('0'-32) : ora !R_PAL : sta !HUD_MAP,x : inx : inx
    pla : clc : adc.w #('0'-32) : ora !R_PAL : sta !HUD_MAP,x : inx : inx
    rts

; HudPutOpName: Prints 13-char opcode mnemonic for opcode A (0..79) from Bank $01 OpNamesTbl
; Advances X by 26 bytes!
HudPutOpName:
    rep #$30
    cmp.w #80 : bcc + : lda.w #79 : +
    asl : asl : asl : asl    ; op * 16
    sta !R_TMP0
    ldy.w #$0000
.hpo_lp:
    phx
    tya : clc : adc !R_TMP0 : tax
    lda $01D200,x            ; Bank $01 OpNamesTbl (16 B per opcode, null/space padded)
    plx
    and.w #$00FF
    beq .hpo_dn
    jsr HudPutChar
    iny
    cpy.w #13
    bne .hpo_lp
.hpo_dn:
    rts

; DrawModalBox: Draws framed dark box rows 4..24, cols 1..30 in !HUD_MAP
DrawModalBox:
    rep #$30
    ; Top border row 4
    ldx.w #(4*64+1*2)
    lda.w #(!T_TL|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_HTOP|!HUD_CYAN)
    ldy.w #28
.dmb_t:
    sta !HUD_MAP,x : inx : inx : dey : bne .dmb_t
    lda.w #(!T_TR|!HUD_CYAN) : sta !HUD_MAP,x

    ; Interior rows 5..23
    lda.w #5 : sta !R_ROW
.dmb_r:
    lda !R_ROW : asl : asl : asl : asl : asl : asl : clc : adc.w #2 : tax
    lda.w #(!T_VLEFT|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_SPACE|!HUD_WHITE)
    ldy.w #28
.dmb_in:
    sta !HUD_MAP,x : inx : inx : dey : bne .dmb_in
    lda.w #(!T_VRIGHT|!HUD_CYAN) : sta !HUD_MAP,x
    inc !R_ROW : lda !R_ROW : cmp.w #24 : bne .dmb_r

    ; Bottom border row 24
    ldx.w #(24*64+1*2)
    lda.w #(!T_BL|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_HBOT|!HUD_CYAN)
    ldy.w #28
.dmb_b:
    sta !HUD_MAP,x : inx : inx : dey : bne .dmb_b
    lda.w #(!T_BR|!HUD_CYAN) : sta !HUD_MAP,x

    ; Crisp metallic horizontal divider bar on Row 7 (separates header+progress/legend from bytecode!)
    ldx.w #(7*64+1*2)
    lda.w #(!T_DIV_L|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_DIV_M|!HUD_CYAN)
    ldy.w #28
.dmb_div:
    sta !HUD_MAP,x : inx : inx : dey : bne .dmb_div
    lda.w #(!T_DIV_R|!HUD_CYAN) : sta !HUD_MAP,x
    rts

; ============================================================================
; BuildHudFull: Rebuilds entire BG2 HUD staging buffer (!HUD_MAP) for current state
; ============================================================================
BuildHudFull:
    rep #$30
    jsr HudClearAll
    ; Row 2: sleek 3px beveled metallic separator rail (rest transparent!)
    ldx.w #(2*64)
    lda.w #(!T_RAIL|!HUD_CYAN)
    ldy.w #32
.bhf_rail:
    sta !HUD_MAP,x : inx : inx : dey : beq + : jmp .bhf_rail : +

BuildHudPlayFast:
    rep #$30
    ; ---- Top HUD Bar (Rows 0, 1) ----
    lda.w #$0000 : jsr HudFillRowPanel
    lda.w #$0001 : jsr HudFillRowPanel

    ; Row 0: [EMBLEM] GENRE  #SEED  [COIN]SCR:00  HP:♥♥♥
    ldx.w #(0*64+0*2)
    lda.w #(!T_EMBLEM|!HUD_CYAN) : sta !HUD_MAP,x
    lda.w #!HUD_CYAN : sta !R_PAL
    lda !TEL_GENRE : asl : tax
    lda GenreStrPtrs,x : sta !R_PTR
    ldx.w #(0*64+1*2)
    jsr HudPutStrRom

    ; #Seed (2 digits)
    ldx.w #(0*64+9*2)
    lda.w #!HUD_SLATE : sta !R_PAL
    lda.w #'#' : jsr HudPutChar
    lda !TEL_SEED : jsr HudPutDec2

    ; [COIN] SCR:xx
    ldx.w #(0*64+13*2)
    lda.w #(!T_COIN|!HUD_GOLD) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_GOLD : sta !R_PAL
    lda.w #StrScr : sta !R_PTR : jsr HudPutStrRom
    lda !G_SCORE : jsr HudPutDec2

    ; HP Hearts (up to 5 glossy hearts at cols 26..30)
    ldx.w #(0*64+23*2)
    lda.w #!HUD_RED : sta !R_PAL
    lda.w #StrHp : sta !R_PTR : jsr HudPutStrRom
    ldy.w #$0000
.bhf_hp:
    cpy !CFG_HP_MAX : bcc + : jmp .bhf_hp_dn : +
    cpy !G_HP : bcc + : jmp .bhf_hp_em : +
    lda.w #(!T_HEART_FULL|!HUD_WHITE) : brl .bhf_hp_st
.bhf_hp_em:
    lda.w #(!T_HEART_EMPTY|!HUD_WHITE)
.bhf_hp_st:
    sta !HUD_MAP,x : inx : inx
    iny : cpy.w #5 : beq + : jmp .bhf_hp : +
.bhf_hp_dn:

    ; Row 1: [STAR] GOAL & [CLOCK] Timer & 60FPS Badge (or WIN/LOSE banner!)
    lda !G_STATUS : bne + : jmp .bhf_r1_play : +
    cmp.w #$0001 : bne + : jmp .bhf_r1_win : +
    ; LOSE
    ldx.w #(1*64+1*2)
    lda.w #!HUD_RED : sta !R_PAL
    lda.w #StrLoseBanner : sta !R_PTR : jsr HudPutStrRom
    brl .bhf_bot
.bhf_r1_win:
    ldx.w #(1*64+1*2)
    lda.w #!HUD_GREEN : sta !R_PAL
    lda.w #StrWinBanner : sta !R_PTR : jsr HudPutStrRom
    brl .bhf_bot

.bhf_r1_play:
    lda !TEL_STATE : bne .bhf_r1_goal
    ldx.w #(1*64+0*2)
    lda.w #(!T_SPARK|!HUD_GOLD) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_GOLD : sta !R_PAL
    lda.w #StrCodingTop : sta !R_PTR : jsr HudPutStrRom
    brl .bhf_r1_tmr
.bhf_r1_goal:
    ldx.w #(1*64+0*2)
    lda.w #(!T_STAR|!HUD_GOLD) : sta !HUD_MAP,x
    lda.w #!HUD_WHITE : sta !R_PAL
    lda !CFG_GOAL : asl : tax
    lda GoalStrPtrs,x : sta !R_PTR
    ldx.w #(1*64+1*2)
    jsr HudPutStrRom
.bhf_r1_tmr:

    ; Timer seconds = G_FRAME / 60 (fast hardware divider $4204/$4206!)
    lda !G_FRAME : sta $4204
    sep #$20 : lda.b #60 : sta $4206
    nop : nop : nop : nop : nop : nop : nop : nop
    rep #$20
    ldx.w #(1*64+18*2)
    lda.w #(!T_CLOCK|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_SLATE : sta !R_PAL
    lda $4214 : jsr HudPutDec2
    lda.w #'S' : jsr HudPutChar

    ldx.w #(1*64+26*2)
    lda.w #!HUD_GREEN : sta !R_PAL
    lda.w #Str60Fps : sta !R_PTR : jsr HudPutStrRom

    ; ---- Bottom Bar (Rows 26, 27) ----
.bhf_bot:
    lda.w #26 : jsr HudFillRowPanel
    lda.w #27 : jsr HudFillRowPanel

    ; Row 26: Live Rule Flash if active, else pixel-art colored SNES button dock!
    lda !TEL_STATE : bne + : jmp .bhf_bot_gen : +
    lda !G_RULE_FLASH : bne + : jmp .bhf_bot_ctrl : +
    lda !G_LAST_RULE : cmp.w #80 : bcc + : jmp .bhf_bot_ctrl : +
    ldx.w #(26*64+1*2)
    lda.w #(!T_ARROW|!HUD_GREEN) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_GREEN : sta !R_PAL
    lda.w #StrRuleHit : sta !R_PTR : jsr HudPutStrRom
    lda !G_LAST_RULE : jsr HudPutOpName
    brl .bhf_row27

.bhf_bot_gen:
    ldx.w #(26*64+1*2)
    lda.w #(!T_SPARK|!HUD_GOLD) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_GOLD : sta !R_PAL
    lda.w #StrLlmRun : sta !R_PTR : jsr HudPutStrRom
    brl .bhf_row27

.bhf_bot_ctrl:
    ; Pixel-art colored SNES button icons: (A)NEW (L)(R)GENRE (X)CODE (B)ACT (ST)RST
    ldx.w #(26*64+1*2)
    lda.w #(!T_BTN_A|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_WHITE : sta !R_PAL
    lda.w #StrBtnNew : sta !R_PTR : jsr HudPutStrRom

    ldx.w #(26*64+6*2)
    lda.w #(!T_BTN_L|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #(!T_BTN_R|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #StrBtnGenre : sta !R_PTR : jsr HudPutStrRom

    ldx.w #(26*64+14*2)
    lda.w #(!T_BTN_X|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #StrBtnCode : sta !R_PTR : jsr HudPutStrRom

    ldx.w #(26*64+20*2)
    lda.w #(!T_BTN_B|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #StrBtnAct : sta !R_PTR : jsr HudPutStrRom

    ldx.w #(26*64+25*2)
    lda.w #(!T_BTN_ST|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_SLATE : sta !R_PAL
    lda.w #StrBtnRst : sta !R_PTR : jsr HudPutStrRom

.bhf_row27:
    ldx.w #(27*64+1*2)
    lda.w #(!T_SPARK|!HUD_GOLD) : sta !HUD_MAP,x
    ldx.w #(27*64+3*2)
    lda.w #!HUD_SLATE : sta !R_PAL
    lda.w #StrFooter : sta !R_PTR : jsr HudPutStrRom
    ldx.w #(27*64+30*2)
    lda.w #(!T_SPARK|!HUD_GOLD) : sta !HUD_MAP,x

    ; ---- Modal Overlays for STATE 0 (LLM Coding) or STATE 2 (X Code Inspector) ----
    lda !TEL_STATE
    bne + : jmp .bhf_modal_gen : +
    cmp.w #$0002 : beq + : jmp .bhf_done : +
    jmp .bhf_modal_insp
.bhf_done:
    rts

    ; ---- STATE 0: Live SuperFX 1.58-bit MinGRU Streaming Code Modal ----
.bhf_modal_gen:
    jsr DrawModalBox
    ldx.w #(5*64+3*2)
    lda.w #(!T_SPARK|!HUD_GOLD) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_GOLD : sta !R_PAL
    lda.w #StrCodingHdr : sta !R_PTR : jsr HudPutStrRom
    lda !TEL_GENRE : asl : tax
    lda GenreStrPtrs,x : sta !R_PTR
    ldx.w #(5*64+21*2)
    lda.w #!HUD_CYAN : sta !R_PAL
    jsr HudPutStrRom

    ; Progress bar on Row 6: CODE:XX/40 [##########]
    ldx.w #(6*64+3*2)
    lda.w #!HUD_WHITE : sta !R_PAL
    lda.w #StrBytes : sta !R_PTR : jsr HudPutStrRom
    lda !TEL_PROGLEN : jsr HudPutDec2
    lda.w #'/' : jsr HudPutChar
    lda.w #40 : jsr HudPutDec2

    ; Sleek bracketed 10-cell beveled visual progress bar at cols 16..27
    ldx.w #(6*64+16*2)
    lda.w #(!T_PB_L|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    lda !TEL_PROGLEN : lsr : lsr : sta !R_TMP1  ; 0..10
    ldy.w #$0000
.bhf_pbar:
    cpy !R_TMP1 : bcc + : jmp .bhf_pb_e : +
    lda.w #(!T_BAR_FULL|!HUD_WHITE) : brl .bhf_pb_s
.bhf_pb_e:
    lda.w #(!T_BAR_EMPTY|!HUD_SLATE)
.bhf_pb_s:
    sta !HUD_MAP,x : inx : inx
    iny : cpy.w #10 : beq + : jmp .bhf_pbar : +
    lda.w #(!T_PB_R|!HUD_CYAN) : sta !HUD_MAP,x

    ; Stream generated opcodes in 2 columns (up to 32 shown cleanly, rows 8..23!)
    jsr DrawProgramListing
    rts

    ; ---- STATE 2: X-Pause AI Code Inspector Modal ----
.bhf_modal_insp:
    jsr DrawModalBox
    ldx.w #(5*64+3*2)
    lda.w #(!T_SPARK|!HUD_GOLD) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_GOLD : sta !R_PAL
    lda.w #StrInspHdr : sta !R_PTR : jsr HudPutStrRom
    ldx.w #(5*64+21*2)
    lda.w #(!T_BTN_X|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_CYAN : sta !R_PAL
    lda.w #StrResume : sta !R_PTR : jsr HudPutStrRom

    ldx.w #(6*64+3*2)
    lda.w #(!T_ARROW|!HUD_GREEN) : sta !HUD_MAP,x : inx : inx
    lda.w #!HUD_GREEN : sta !R_PAL
    lda.w #StrInspLegG : sta !R_PTR : jsr HudPutStrRom
    ldx.w #(6*64+17*2)
    lda.w #!HUD_GOLD : sta !R_PAL
    lda.w #StrInspLegY : sta !R_PTR : jsr HudPutStrRom

    jsr DrawProgramListing
    rts

; DrawProgramListing: Renders $70:0100.. (TEL_PROGLEN opcodes) in 2 columns across Rows 8..23
; (Left col = ops 0..15, Right col = ops 16..31; if prog_len > 32, shows latest 32!)
DrawProgramListing:
    rep #$30
    stz !R_TMP2              ; start_idx = 0
    lda !TEL_PROGLEN : cmp.w #33 : bcs + : jmp .dpl_go : +
    sec : sbc.w #32 : sta !R_TMP2
.dpl_go:
    stz !R_ROW               ; i = 0..31 display slot
.dpl_lp:
    lda !R_TMP2 : clc : adc !R_ROW
    cmp !TEL_PROGLEN : bcs + : jmp .dpl_has : +
    rts
.dpl_has:
    sta !R_TMP1              ; prog_idx
    ; Compute screen (row, col):
    ; if i < 16: row = 8 + i, col = 2
    ; else:      row = 8 + (i - 16), col = 16
    lda !R_ROW : cmp.w #16 : bcc + : jmp .dpl_right : +
    clc : adc.w #8
    asl : asl : asl : asl : asl : asl
    clc : adc.w #(2*2) : tax
    brl .dpl_col_ok
.dpl_right:
    sec : sbc.w #16 : clc : adc.w #8
    asl : asl : asl : asl : asl : asl
    clc : adc.w #(16*2) : tax
.dpl_col_ok:
    ; Read opcode byte from Cart SRAM $70:0100 + prog_idx
    phx
    ldx !R_TMP1
    lda $700100,x
    and.w #$00FF
    plx
    sta !R_COL               ; reuse !R_COL to hold opcode (0..79)

    ; Choose highlight palette!
    ; 1. During GEN (STATE==0): highlight newest token in GREEN!
    lda !TEL_STATE : beq + : jmp .dpl_insp_col : +
    lda !R_TMP1 : inc a : cmp !TEL_PROGLEN : beq + : jmp .dpl_c_w : +
    lda.w #!HUD_GREEN : sta !R_PAL
    lda.w #(!T_ARROW|!HUD_GREEN) : sta !HUD_MAP,x : inx : inx
    brl .dpl_print
.dpl_c_w:
    lda.w #!HUD_WHITE : sta !R_PAL
    lda.w #(!T_SPACE|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx
    brl .dpl_print

.dpl_insp_col:
    ; During INSPECT (STATE==2):
    ;   - If op == G_LAST_RULE -> GREEN + '>' arrow!
    ;   - Else if G_RULE_SEEN[op] != 0 -> GREEN!
    ;   - Else if ENT_A/ENT_B/GOAL/ON_* -> GOLD!
    ;   - Else if AI_*/FIRE_*/CTRL_*/ACT_* -> CYAN!
    ;   - Else -> WHITE!
    lda !R_COL : cmp !G_LAST_RULE : beq + : jmp .dpl_chk_seen : +
    lda.w #!HUD_GREEN : sta !R_PAL
    lda.w #(!T_ARROW|!HUD_GREEN) : sta !HUD_MAP,x : inx : inx
    brl .dpl_print
.dpl_chk_seen:
    phx
    tax : lda !G_RULE_SEEN,x
    plx
    and.w #$00FF
    bne + : jmp .dpl_chk_gold : +
    lda.w #!HUD_GREEN : sta !R_PAL
    lda.w #(!T_STAR|!HUD_GREEN) : sta !HUD_MAP,x : inx : inx
    brl .dpl_print
.dpl_chk_gold:
    lda !R_COL
    cmp.w #35 : bne + : jmp .dpl_is_gold : +
    cmp.w #36 : bne + : jmp .dpl_is_gold : +
    cmp.w #64 : bcs + : jmp .dpl_chk_cyan : +
    cmp.w #78 : bcc + : jmp .dpl_chk_cyan : +
.dpl_is_gold:
    lda.w #!HUD_GOLD : sta !R_PAL
    lda.w #(!T_SPACE|!HUD_GOLD) : sta !HUD_MAP,x : inx : inx
    brl .dpl_print
.dpl_chk_cyan:
    lda !R_COL
    cmp.w #18 : bcs + : jmp .dpl_is_white : +
    cmp.w #31 : bcs + : jmp .dpl_is_cyan : +
    cmp.w #52 : bcs + : jmp .dpl_is_white : +
    cmp.w #64 : bcc + : jmp .dpl_is_white : +
.dpl_is_cyan:
    lda.w #!HUD_CYAN : sta !R_PAL
    lda.w #(!T_SPACE|!HUD_CYAN) : sta !HUD_MAP,x : inx : inx
    brl .dpl_print
.dpl_is_white:
    lda.w #!HUD_WHITE : sta !R_PAL
    lda.w #(!T_SPACE|!HUD_WHITE) : sta !HUD_MAP,x : inx : inx

.dpl_print:
    lda !R_COL
    jsr HudPutOpName
    inc !R_ROW
    lda !R_ROW : cmp.w #32 : beq + : jmp .dpl_lp : +
    rts

; DmaHudMap: DMA 1,792 B (!HUD_MAP) -> VRAM $6800 (BG2 tilemap) during VBlank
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

; DmaHudBarsFast: DMA only Top 2 rows (128B -> $6800) + Bottom 2 rows (128B -> $6B40) during 60 FPS play!
DmaHudBarsFast:
    sep #$20
    lda.b #$80 : sta $2115
    rep #$20
    lda.w #$6800 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(!HUD_MAP&$FFFF) : sta $4302
    lda.w #128 : sta $4305
    sep #$20
    lda.b #$7E : sta $4304
    lda.b #$01 : sta $420B
    rep #$20
    lda.w #$6B40 : sta $2116
    lda.w #((!HUD_MAP+26*64)&$FFFF) : sta $4302
    lda.w #128 : sta $4305
    sep #$20
    lda.b #$01 : sta $420B
    rep #$20
    rts

; DmaOamShadow: DMA 544 B (!OAM_LO + !OAM_HI) -> OAM ($2104) during VBlank
DmaOamShadow:
    rep #$20
    stz $2102                ; OAMADD = 0
    lda.w #$0400 : sta $4300   ; DMA to $2104, mode 0 (1 byte)
    lda.w #!OAM_LO : sta $4302
    lda.w #544 : sta $4305
    sep #$20
    lda.b #$7E : sta $4304
    lda.b #$01 : sta $420B
    rep #$20
    rts

; ============================================================================
; HUD Strings (Bank $00)
; ============================================================================
GenreStrPtrs:
    dw StrG0, StrG1, StrG2, StrG3, StrG4, StrG5
StrG0: db "SHMUP  ", 0
StrG1: db "DODGER ", 0
StrG2: db "CATCHER", 0
StrG3: db "ARENA  ", 0
StrG4: db "BREAKER", 0
StrG5: db "RUNNER ", 0

GoalStrPtrs:
    dw StrGoal0, StrGoal1, StrGoal2, StrGoal3
StrGoal0: db "GOAL:SCORE 10  ", 0
StrGoal1: db "GOAL:SCORE 20  ", 0
StrGoal2: db "GOAL:SURVIVE15S", 0
StrGoal3: db "GOAL:CLEAR ALL ", 0

StrScr:        db "SCR:", 0
StrHp:         db "HP:", 0
Str60Fps:      db "60FPS", 0
StrWinBanner:  db "* YOU WIN!  A:NEW  ST:RETRY *", 0
StrLoseBanner: db "! GAME OVER ! A:NEW ST:RETRY", 0
StrRuleHit:    db "RULE: ", 0
StrLlmRun:     db "SUPERFX 1.58B LLM CODING... ", 0
StrBtnNew:     db "NEW", 0
StrBtnGenre:   db "GENRE", 0
StrBtnCode:    db "CODE", 0
StrBtnAct:     db "ACT", 0
StrBtnRst:     db "RST", 0
StrFooter:     db "SUPERFX AI ARCADE // 60FPS", 0
StrCodingHdr:  db "AI CODING GAME:", 0
StrCodingTop:  db "GSU-2 AI CODING", 0
StrBytes:      db "CODE:", 0
StrInspHdr:    db "AI GAME RULES ", 0
StrResume:     db "RESUME", 0
StrInspLegG:   db "GREEN:FIRED", 0
StrInspLegY:   db "GOLD:RULES", 0
