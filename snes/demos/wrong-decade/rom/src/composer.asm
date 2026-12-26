; ============================================================================
; WRONG DECADE — 65C816 MinGRU 4-Window Composer, Detokenizer & SPC Uploader
; Implements ml/SPEC.md v1.0 §5 + spc/SPC_ABI.md v1.0 §3.2 & §5 bit-for-bit!
; ============================================================================
; Composer State Machine (runs in MainLoop during W1, W2 slack, W3, W4):
;   Each call to ComposerStep executes EXACTLY ONE GSU MinGRU launch -> STOP,
;   copies h[1][0..63] to WRAM !H_SHADOW for 60 Hz Writing Bars, sends audible
;   CMD_BLIP during W1, detokenizes finished units into SRAM !UNIT_STAGE, and
;   streams them to SPC700 ARAM via CMD_UPLOAD_UNIT ($05)!
; ============================================================================

; Composer state fields in Low WRAM ($00:1F00..$00:1F5F -> mirrored in $7E:1F00, 16-bit abs safe!)
!CS_STAGE      = $1F00  ; uint16 stage index (0..26, 27=ALL DONE)
!CS_SUB        = $1F02  ; uint16 sub-item index within stage
!CS_BAR        = $1F04  ; uint16 melody bar index within unit (0..3)
!CS_ROW        = $1F06  ; uint16 melody row cursor within bar (0..15)
!CS_EV         = $1F08  ; uint16 melody event counter within bar
!CS_MAX_EV     = $1F0A  ; uint16 max events allowed per bar (6, 5, or 4)
!CS_MEL_PHASE  = $1F0C  ; uint16 0=need chord prefix, 1=sample pitch, 2=sample dur_fx
!CS_LAST_PITCH = $1F0E  ; uint16 last sampled pitch_tok (56..79)
!CS_MEL_BASE   = $1F10  ; uint16 SRAM dest offset for melody unit ($FC00 or $FD00)
!CS_CH_PTR     = $1F12  ; uint16 WRAM ptr to chord array (!CHORDS_A_TOK or !CHORDS_B_TOK)
!CS_CH_OFF     = $1F14  ; uint16 starting bar index into chord array (0, 2, or 3)
!CS_BAR_END    = $1F16  ; uint16 ending bar count for this melody stage
!CS_BASS_TOKS  = $1F18  ; 4 bytes: sampled bass words for current bass unit
!CS_DRUM_TOKS  = $1F1C  ; 4 bytes: sampled drum words for current drum unit
!CS_FILL_BUF   = $1F20  ; 16 bytes: decoded DRUMS_FILL[0..15] for 4th-bar fill!
!CS_BASSA_TOKS = $1F30  ; 4 bytes: saved BASS_A words for W4 BASS_OUTRO ($1084)!
; (v7 !CS_PR_BUF / !CS_UNIT_LOG / !CS_W3B_VBL / !WIN_W3B live in cpu_defs.inc so MainLoop can see them!)

; ---- ComposerInit: Reset MinGRU session (M_CMD=0) + feed <BOS> (109) ----
ComposerInit:
    rep #$30
    lda #$0000
    sta !CS_STAGE : sta !CS_SUB : sta !CS_BAR : sta !CS_ROW : sta !CS_EV
    sta !CS_MEL_PHASE : sta !TEL_ML_STEPS : sta !TEL_ML_VBL : sta !TEL_ML_TOKS
    sta !TEL_UNITS_SENT : sta !COMP_DONE_MASK
    lda #$FFFF : sta !CS_PR_BUF
    lda.w #!UNIT_LOG : sta !CS_UNIT_LOG
    lda #$0000 : sta.l $700000+!UNIT_LOG

    ; Run GSU MinGRU M_CMD=0 (INIT_SESSION) with selected !TEL_SEED
    lda #$0000 : sta.l $700000+!M_CMD
    lda !TEL_SEED : sta.l $700000+!M_SEED
    lda #$0001 : sta.l $700000+!M_TEMP
    jsr RunGsuMinGruOneStep

    ; Prime stream directly with M_TOK = 96 (<ROLE_CHORDS_A>) — step 1 samples CHORDS_A[0]!
    rep #$20
    lda.w #96 : sta.l $700000+!M_TOK
    lda.w #1  : sta !CS_STAGE
    rts

; ---- RunGsuMinGruOneStep: Launch GSU-2 for 1 MinGRU step -> STOP & update Writing Bars! ----
RunGsuMinGruOneStep:
    rep #$20
    lda !TEL_VBLANKS : sta !TMP4
    lda.l $700000+!M_CMD : beq .no_cnt ; v7: cumulative step count across re-seeds (INIT is not a step!)
    inc !TEL_ML_STEPS
.no_cnt:
    lda #$0001 : sta.l $700000+!V_GSU_CMD
    jsl $7E020C              ; WramRunGsu (RON=1, RAN=1 -> waits for STOP!)

    ; Measure exact VBlanks taken & copy h[1][0..63] ($70:F640) -> WRAM !H_SHADOW ($7E:2740)
    rep #$30
    lda !TEL_VBLANKS : sec : sbc !TMP4
    sta !TEL_ML_LASTVBL
    clc : adc !TEL_ML_VBL : sta !TEL_ML_VBL

    ; v12.3: Copy h[1][0..63] -> !H_SHADOW AND compute live neural-delta activity into !H_ACT!
    ;   act[i] = clamp(|curr - prev| * 2 + (|curr| >> 2), 0..255) -> kills static carry/bias neuron pinning!
    ldx #$0000
    sep #$20
.cp_h1:
    lda.l $700000+!LLM_H1,x
    sta !TMP0                        ; curr (signed int8)
    sec : sbc.l $7E0000+!H_SHADOW,x  ; curr - prev (mod 256 -> take abs delta)
    bpl .dh_pos
    eor #$FF : inc a
.dh_pos:
    asl a : bcc .dh_ok : lda #$FF    ; |delta| * 2, clamped to 255
.dh_ok:
    sta !TMP1
    lda !TMP0 : bpl .mh_pos
    eor #$FF : inc a
.mh_pos:
    lsr a : lsr a                    ; damped |curr| >> 2 (0..31 baseline glow)
    clc : adc !TMP1 : bcc .ah_ok : lda #$FF
.ah_ok:
    cmp.l $7E0000+!H_ACT,x : bcc .ah_keep
    sta.l $7E0000+!H_ACT,x
.ah_keep:
    lda !TMP0 : sta.l $7E0000+!H_SHADOW,x
    inx : cpx.w #64 : bne .cp_h1
    rep #$30

    ; Trigger Writing Bars HDMA rebuild ONLY when BG0 Writing Bars active (zero NMI overhead during silent W3/W3B slack!)
    lda !BG0_MODE : cmp.w #1 : beq .set_hd
    cmp.w #4 : bne .no_hd
.set_hd:
    lda !TEL_ML_STEPS : and #$003F : sta.l $7E0000+!H_FLASH_IDX
    lda #$0002 : sta !H_FLASH_TMR
    lda #$0001 : sta !H_DIRTY
.no_hd:
    ; v8 Twist Live Proof (#785): capture REAL live MinGRU h0 + Top-8 softmax weights -> 32-band BG2 meter!
    lda !BG2_MODE : cmp.w #6 : bne .no_mlv
    jsr CaptureMlLogitsToMeter
.no_mlv:
    rts

; CaptureMlLogitsToMeter: Populate !ML_VIS_BARS[0..31] from live SRAM !LLM_H0 + !TOP_IDX/!TOP_W/!M_OUT_TOK!
CaptureMlLogitsToMeter:
    rep #$30
    ldy #$0000
.ml_h0:
    tya : asl a : tax
    lda.l $700000+!LLM_H0,x : and #$00FF
    bit #$0080 : beq .ml_hp
    eor #$00FF : inc a : and #$00FF
.ml_hp:
    lsr a : lsr a : lsr a : lsr a            ; 0..7 real |h0[2*i]| neural floor!
    tyx
    sep #$20 : sta.l $7E0000+!ML_VIS_BARS,x : rep #$20
    iny : cpy.w #32 : bne .ml_h0

    lda.l $700000+!M_CMD : cmp.w #2 : bne .ml_done
    lda.l $700000+!MS_KLIM : asl a : sta !TMP0 ; klim * 2 (<= 16)
    ldy #$0000
.ml_top:
    cpy !TMP0 : bcs .ml_done
    tyx
    lda.l $700000+!TOP_IDX,x : sta !TMP1       ; candidate token ID
    lda.l $700000+!TOP_W,x : lsr a : lsr a : lsr a : lsr a ; 0..15 real softmax weight!
    clc : adc.w #8 : sta !TMP2                 ; spike height 8..23
    lda !TMP1 : cmp.l $700000+!M_OUT_TOK : bne .ml_col
    lda.w #24 : sta !TMP2                      ; Winning sampled token locks 24 peak cap!
.ml_col:
    lda !TMP1 : cmp.w #56 : bcc .ml_mod
    cmp.w #80 : bcs .ml_mod
    sec : sbc.w #52 : bra .ml_put               ; Pitch tokens 56..79 -> centered cols 4..27!
.ml_mod:
    and #$001F
.ml_put:
    tax
    sep #$20
    lda !TMP2
    cmp.l $7E0000+!ML_VIS_BARS,x : bcc .ml_nxt
    sta.l $7E0000+!ML_VIS_BARS,x
.ml_nxt:
    rep #$20
    iny : iny : bra .ml_top
.ml_done:
    rts

; ---- MlStepPrefix(A = next_tok_after_commit): Commit current M_TOK via M_CMD=1, then load A! ----
MlStepPrefix:
    rep #$20
    pha
    lda #$0001 : sta.l $700000+!M_CMD
    jsr RunGsuMinGruOneStep
    rep #$20
    pla
    sta.l $700000+!M_TOK
    rts

; ---- MlStepSample(X = lo, Y = hi): Sample 1 token in [lo..hi], log to TOK_RING, blip if W1! ----
; Returns sampled token in 16-bit A!
MlStepSample:
    rep #$30
    txa : sta.l $700000+!M_LO
    tya : sta.l $700000+!M_HI
    lda #$0002 : sta.l $700000+!M_CMD
    jsr RunGsuMinGruOneStep

    rep #$30
    lda.l $700000+!M_OUT_TOK
    pha
    ; Append to SRAM TOK_RING ($70:FA00) if < 512
    ldx !TEL_ML_TOKS
    cpx.w #512 : bcs .ring_full
    sep #$20
    sta.l $700000+!TOK_RING,x
    rep #$20
    inc !TEL_ML_TOKS
.ring_full:
    ; v12: Clean classic decrunch blips ONLY on W1 (NO green 4-spark clump on b1!)
    lda !COMP_WIN : cmp.w #1 : bne .chk_w4_chime
    pla : pha
    jsr SendTokenBlip
    bra .no_blip
.chk_w4_chime:
    ; v8 Live Proof (W4 b23 r8..b24 r14): trigger soft echoing glass-bell chime on each real generated pitch note!
    cmp.w #4 : bne .no_blip
    pla : pha
    cmp.w #57 : bcc .no_blip
    cmp.w #80 : bcs .no_blip
    jsr SendTokenBlip
.no_blip:
    pla
    rts

; ---- SendTokenBlip(A = tok): Map token -> A-minor MIDI pitch & send SPC CMD_BLIP ($02)! ----
SendTokenBlip:
    rep #$30
    cmp.w #57 : bcc .use_scale
    cmp.w #80 : bcs .use_scale
    sec : sbc.w #56 : tax
    sep #$20
    lda.l $420000+!ML_VOCAB_OFF+$24,x ; PITCH_TABLE[tok - 56]
    bra .do_blip
.use_scale:
    and #$000F : tax
    sep #$20
    lda.l $420000+!ML_VOCAB_OFF+$5C,x ; BLIP_SCALE_LUT[tok & 15]
.do_blip:
    sta $2141                ; A1 = midi_note
    ldx !COMP_WIN : cpx.w #4 : beq .w4_vol
    lda #88 : sta $2142      ; A2 = vol (crisp W1 decrunch blip)
    lda #2  : sta $2143      ; A3 = dur_ticks
    bra .go_blip
.w4_vol:
    lda #52 : sta $2142      ; A2 = vol (delicate echoing glass-bell chime during Twist Live Proof!)
    lda #3  : sta $2143
.go_blip:
    lda #$02                 ; CMD_BLIP
    jsl $7E0210              ; WramSpcSendCmd
    rep #$30
    rts

; ---- UploadUnitFromSram(X = sram_src, Y = aram_dst, A = n_triplets) ----
; v7: also appends [aram_dst u16, n_bytes u16, bytes...] to SRAM !UNIT_LOG for bit-exact bsnes audit!
UploadUnitFromSram:
    rep #$30
    stx !TMP0
    sty !TMP1
    sta !TMP2                ; n_triplets (1..85)
    ; --- Append audit log record (bounded to $C400..$D3FF) ---
    lda !CS_UNIT_LOG : cmp.w #!UNIT_LOG+$0F00 : bcs .log_skip
    tax
    lda !TMP1 : sta.l $700000,x : inx : inx
    lda !TMP2 : asl a : clc : adc !TMP2 : sta.l $700000,x : inx : inx ; n_bytes = 3*n_tr
    sta !TMP3
    ldy !TMP0
.log_cp:
    phx : tyx : lda.l $700000,x : plx
    sep #$20 : sta.l $700000,x : rep #$20
    inx : iny : dec !TMP3 : bne .log_cp
    stx !CS_UNIT_LOG
    lda #$0000 : sta.l $700000,x ; terminator (dst=0)
.log_skip:
    sep #$20
    lda !TMP1   : sta $2141  ; aram_dst_lo
    lda !TMP1+1 : sta $2142  ; aram_dst_hi
    lda !TMP2   : sta $2143  ; n_triplets
    lda #$05                 ; CMD_UPLOAD_UNIT
    jsl $7E0210              ; WramSpcSendCmd

    rep #$30
    ldx !TMP0
    ldy !TMP2
    beq .up_done
.up_lp:
    sep #$20
    lda.l $700000,x : sta $2141 : inx
    lda.l $700000,x : sta $2142 : inx
    lda.l $700000,x : sta $2143 : inx
    lda #$00                 ; triplet continuation (cmd=0)
    jsl $7E0210
    dey : bne .up_lp
.up_done:
    rep #$30
    rts

; ============================================================================
; ComposerStepWindow: Execute ONE MinGRU GSU step for active !COMP_WIN (1..4)!
; Sets bit in !COMP_DONE_MASK when the active window completes all its units!
; ============================================================================
ComposerStepWindow:
    rep #$30
    lda !COMP_WIN : beq .cw_ret
    ; Check if this window is already finished
    dec a : asl a : tax
    lda.l WinBitLut,x
    and !COMP_DONE_MASK
    bne .cw_ret

    lda !CS_STAGE
    asl a : tax
    jmp (StageJumpTable,x)
.cw_ret:
    rts

WinBitLut:
    dw $0001, $0002, $0004, $0008, $0010

StageJumpTable:
    ; Window 1 (Bar 1 DECRUNCH, 1975 Seed A): stages 0..13
    dw Stg_W1_ChA_Pre, Stg_W1_ChA_Tok     ; 0, 1  -> CHORDS_A ($1000)
    dw Stg_W1_ChB_Pre, Stg_W1_ChB_Tok     ; 2, 3  -> CHORDS_B ($1012, overwritten by W3!)
    dw Stg_W1_Arp_Pre, Stg_W1_Arp_Tok     ; 4, 5  -> ARP_CFG  ($1024)
    dw Stg_W1_BasA_Pre, Stg_W1_BasA_Tok   ; 6, 7  -> BASS_A   ($1040)
    dw Stg_W1_DrmA_Pre, Stg_W1_DrmA_Tok   ; 8, 9  -> DRUMS_A  (staged)
    dw Stg_W1_Fill_Pre, Stg_W1_Fill_Tok   ; 10,11 -> DRUMS_FILL ($1150) + DRUMS_A ($10C8)
    dw Stg_W1_LdA_Pre, Stg_W1_LdA_Bars    ; 12,13 -> LEAD_A b0-1 (staged @ $FD00) -> W1 DONE!
    ; Window 2 (Bar 2 FISSION slack): stages 14..15
    dw Stg_W2_LdA_Bars                    ; 14    -> LEAD_A b2-3 -> upload $1180
    dw Stg_W2_Commit                      ; 15    -> commit -> SNAPSHOT h_A -> W2 DONE!
    ; Window 3 (Bar 11 FREEZE #1, 1994 Seed B): stages 16..24
    dw Stg_W3_Init, Stg_W3_Ch_Tok         ; 16,17 -> re-seed B, CHORDS_B ($1012)
    dw Stg_W3_Bas_Pre, Stg_W3_Bas_Tok     ; 18,19 -> BASS_B   ($1084)
    dw Stg_W3_Drm_Pre, Stg_W3_Drm_Tok     ; 20,21 -> DRUMS_B  ($110C)
    dw Stg_W3_Ld_Pre, Stg_W3_Ld_Bars      ; 22,23 -> LEAD_B   ($1204)
    dw Stg_W3_Commit                      ; 24    -> commit -> SNAPSHOT h_B -> W3 DONE!
    ; Window 3B (Bars 12..17 Act II slack, 2029 Seed C): stages 25..31
    dw Stg_W3B_Init, Stg_W3B_Ch_Tok       ; 25,26 -> re-seed C, CHORDS_C ($1540)
    dw Stg_W3B_Bas_Pre, Stg_W3B_Bas_Tok   ; 27,28 -> BASS_C   ($1554)
    dw Stg_W3B_Ld_Pre, Stg_W3B_Ld_Bars    ; 29,30 -> LEAD_C   ($1598)
    dw Stg_W3B_Commit                     ; 31    -> commit -> SNAPSHOT h_C -> W3B DONE!
    ; Window 4 (Bar 23 FREEZE #2): stages 32..37
    dw Stg_W4_Lsd_Pre, Stg_W4_Lsd_Set     ; 32,33 -> 128-D h(alpha) LERP per bar
    dw Stg_W4_Lsd_Bar                     ; 34    -> LEAD_LSD ($1288)
    dw Stg_W4_Out_Pre, Stg_W4_Out_Bars    ; 35,36 -> restore h_A, 4-bar OUTRO ($1350) -> W4 DONE!
    dw Stg_Idle                           ; 37    -> ALL DONE

Stg_Idle:
    rts

; ---- W1: CHORDS_A (4 x [0..11] -> $1000, 6 triplets) ----
Stg_W1_ChA_Pre:
    lda.w #96 : jsr MlStepPrefix ; <ROLE_CHORDS_A>
    lda #$0000 : sta !CS_SUB
    inc !CS_STAGE : rts
Stg_W1_ChA_Tok:
    ldx.w #0 : ldy.w #11 : jsr MlStepSample
    ldx !CS_SUB : sep #$20 : sta.l $7E0000+!CHORDS_A_TOK,x : rep #$20
    inc !CS_SUB : lda !CS_SUB : cmp.w #4 : bcc .r
    ; Detokenize CHORDS_A -> !UNIT_STAGE ($FC00, 18 B) & upload to $1000 (6 tr)
    ldx.w #!CHORDS_A_TOK : jsr DetokChords
    ldx.w #!UNIT_STAGE : ldy #$1000 : lda.w #6 : jsr UploadUnitFromSram
    lda !TEL_UNITS_SENT : ora #$0001 : sta !TEL_UNITS_SENT
    inc !CS_STAGE
.r: rts

; ---- W1: CHORDS_B (4 x [0..11] -> $1012, 6 triplets) ----
Stg_W1_ChB_Pre:
    lda.w #97 : jsr MlStepPrefix ; <ROLE_CHORDS_B>
    lda #$0000 : sta !CS_SUB
    inc !CS_STAGE : rts
Stg_W1_ChB_Tok:
    ldx.w #0 : ldy.w #11 : jsr MlStepSample
    ldx !CS_SUB : sep #$20 : sta.l $7E0000+!CHORDS_B_TOK,x : rep #$20
    inc !CS_SUB : lda !CS_SUB : cmp.w #4 : bcc .r
    ldx.w #!CHORDS_B_TOK : jsr DetokChords
    ldx.w #!UNIT_STAGE : ldy #$1012 : lda.w #6 : jsr UploadUnitFromSram
    lda !TEL_UNITS_SENT : ora #$0002 : sta !TEL_UNITS_SENT
    inc !CS_STAGE
.r: rts

; ---- W1: ARP_CFG (2 x [12..14] -> $1024, 1 triplet) ----
Stg_W1_Arp_Pre:
    lda.w #98 : jsr MlStepPrefix ; <ROLE_ARP>
    lda #$0000 : sta !CS_SUB
    inc !CS_STAGE : rts
Stg_W1_Arp_Tok:
    ldx.w #12 : ldy.w #14 : jsr MlStepSample
    sec : sbc.w #12
    ldx !CS_SUB : sep #$20 : sta.l $700000+!UNIT_STAGE,x : rep #$20
    inc !CS_SUB : lda !CS_SUB : cmp.w #2 : bcc .r
    sep #$20 : lda #$00 : sta.l $700000+!UNIT_STAGE+2 : rep #$20
    ldx.w #!UNIT_STAGE : ldy #$1024 : lda.w #1 : jsr UploadUnitFromSram
    inc !CS_STAGE
.r: rts

; ---- W1: BASS_A (4 x [16..31] -> $1040, 22 triplets) ----
Stg_W1_BasA_Pre:
    lda.w #99 : jsr MlStepPrefix ; <ROLE_BASS_A>
    lda #$0000 : sta !CS_SUB
    inc !CS_STAGE : rts
Stg_W1_BasA_Tok:
    ldx.w #16 : ldy.w #31 : jsr MlStepSample
    ldx !CS_SUB : sep #$20 : sta !CS_BASS_TOKS,x : sta !CS_BASSA_TOKS,x : rep #$20
    inc !CS_SUB : lda !CS_SUB : cmp.w #4 : bcc .r
    ldx.w #!CHORDS_A_TOK : jsr DetokBass
    ldx.w #!UNIT_STAGE : ldy #$1040 : lda.w #22 : jsr UploadUnitFromSram
    lda !TEL_UNITS_SENT : ora #$0004 : sta !TEL_UNITS_SENT
    inc !CS_STAGE
.r: rts

; ---- W1: DRUMS_A (4 x [32..47]) ----
Stg_W1_DrmA_Pre:
    lda.w #101 : jsr MlStepPrefix ; <ROLE_DRUMS_A>
    lda #$0000 : sta !CS_SUB
    inc !CS_STAGE : rts
Stg_W1_DrmA_Tok:
    ldx.w #32 : ldy.w #47 : jsr MlStepSample
    ldx !CS_SUB : sep #$20 : sta !CS_DRUM_TOKS,x : rep #$20
    inc !CS_SUB : lda !CS_SUB : cmp.w #4 : bcc .r
    inc !CS_STAGE
.r: rts

; ---- W1: DRUMS_FILL (4 x [32..55] -> $1150, 6 tr; also finalizes & uploads DRUMS_A $10C8, 22 tr!) ----
Stg_W1_Fill_Pre:
    lda.w #103 : jsr MlStepPrefix ; <ROLE_DRUM_FILL>
    lda #$0000 : sta !CS_SUB
    inc !CS_STAGE : rts
Stg_W1_Fill_Tok:
    ldx.w #32 : ldy.w #55 : jsr MlStepSample
    ldx !CS_SUB : sep #$20 : sta.l $7E0000+!DRUM_FILL_TOK,x : rep #$20
    inc !CS_SUB : lda !CS_SUB : cmp.w #4 : bcc .r
    ; Detokenize DRUMS_FILL (16 B -> !CS_FILL_BUF & !UNIT_STAGE) -> upload $1150 (6 tr)
    jsr DetokDrumFill
    ldx.w #!UNIT_STAGE : ldy #$1150 : lda.w #6 : jsr UploadUnitFromSram
    ; Detokenize DRUMS_A (64 B using groove + fill[8..15]) -> upload $10C8 (22 tr)
    jsr DetokDrums64
    ldx.w #!UNIT_STAGE : ldy #$10C8 : lda.w #22 : jsr UploadUnitFromSram
    lda !TEL_UNITS_SENT : ora #$0050 : sta !TEL_UNITS_SENT
    inc !CS_STAGE
.r: rts

; ---- W1: LEAD_A b0-1 (cap 7 ev/bar, staged at SRAM $FD00..$FD7F!) ----
Stg_W1_LdA_Pre:
    lda.w #104 : jsr MlStepPrefix ; <ROLE_LEAD_A>
    lda #$0000 : sta !CS_BAR : sta !CS_ROW : sta !CS_EV : sta !CS_MEL_PHASE
    lda.w #7 : sta !CS_MAX_EV
    lda.w #$FD00 : sta !CS_MEL_BASE
    lda.w #!CHORDS_A_TOK : sta !CS_CH_PTR
    lda.w #0 : sta !CS_CH_OFF
    lda.w #2 : sta !CS_BAR_END
    lda.w #1 : sta !CS_PR_BUF        ; Piano Roll buf 1 = LEAD_A
    inc !CS_STAGE : rts
Stg_W1_LdA_Bars:
    jsr StepMelodyBar
    bcc .r
    ; W1 COMPLETE! Prep W2 for LEAD_A bars 2-3!
    lda.w #4 : sta !CS_BAR_END
    inc !CS_STAGE
    lda !COMP_DONE_MASK : ora #$0001 : sta !COMP_DONE_MASK
.r: rts

; ---- W2: LEAD_A b2-3 -> upload full 128 B LEAD_A to $1180 (43 tr) ----
Stg_W2_LdA_Bars:
    jsr StepMelodyBar
    bcc .r
    ldx.w #$FD00 : ldy #$1180 : lda.w #43 : jsr UploadUnitFromSram
    lda !TEL_UNITS_SENT : ora #$0080 : sta !TEL_UNITS_SENT
    inc !CS_STAGE
.r: rts

; ---- W2: commit last LEAD_A token -> SNAPSHOT h_A (1975 latent) -> W2 DONE! ----
Stg_W2_Commit:
    lda.w #0 : jsr MlStepPrefix
    ldy.w #!H_SNAP_A : jsr SnapshotH
    inc !CS_STAGE
    lda !COMP_DONE_MASK : ora #$0002 : sta !COMP_DONE_MASK
    rts

; ============================================================================
; v7 W3 (Bar 11 FREEZE #1): 1994 Seed B re-seed -> CHORDS_B, BASS_B, DRUMS_B, LEAD_B
; ============================================================================
Stg_W3_Init:
    ldx.w #2 : jsr ReseedMinGru      ; Seed B
    inc !CS_STAGE : rts
Stg_W3_Ch_Tok:
    ldx.w #0 : ldy.w #11 : jsr MlStepSample
    ldx !CS_SUB : sep #$20 : sta.l $7E0000+!CHORDS_B_TOK,x : rep #$20
    inc !CS_SUB : lda !CS_SUB : cmp.w #4 : bcc .r
    ldx.w #!CHORDS_B_TOK : jsr DetokChords
    ldx.w #!UNIT_STAGE : ldy #$1012 : lda.w #6 : jsr UploadUnitFromSram
    lda !TEL_UNITS_SENT : ora #$0002 : sta !TEL_UNITS_SENT
    inc !CS_STAGE
.r: rts
Stg_W3_Bas_Pre:
    lda.w #99 : jsr MlStepPrefix     ; <ROLE_BASS_A>
    lda #$0000 : sta !CS_SUB : inc !CS_STAGE : rts
Stg_W3_Bas_Tok:
    ldx.w #16 : ldy.w #31 : jsr MlStepSample
    ldx !CS_SUB : sep #$20 : sta !CS_BASS_TOKS,x : rep #$20
    inc !CS_SUB : lda !CS_SUB : cmp.w #4 : bcc .r
    ldx.w #!CHORDS_B_TOK : jsr DetokBass
    ldx.w #!UNIT_STAGE : ldy #$1084 : lda.w #22 : jsr UploadUnitFromSram
    lda !TEL_UNITS_SENT : ora #$0008 : sta !TEL_UNITS_SENT
    inc !CS_STAGE
.r: rts
Stg_W3_Drm_Pre:
    lda.w #101 : jsr MlStepPrefix    ; <ROLE_DRUMS_A>
    lda #$0000 : sta !CS_SUB : inc !CS_STAGE : rts
Stg_W3_Drm_Tok:
    ldx.w #32 : ldy.w #47 : jsr MlStepSample
    ldx !CS_SUB : sep #$20 : sta !CS_DRUM_TOKS,x : rep #$20
    inc !CS_SUB : lda !CS_SUB : cmp.w #4 : bcc .r
    jsr DetokDrums64
    ldx.w #!UNIT_STAGE : ldy #$110C : lda.w #22 : jsr UploadUnitFromSram
    lda !TEL_UNITS_SENT : ora #$0020 : sta !TEL_UNITS_SENT
    inc !CS_STAGE
.r: rts
Stg_W3_Ld_Pre:
    lda.w #104 : jsr MlStepPrefix    ; <ROLE_LEAD_A>
    lda #$0000 : sta !CS_BAR : sta !CS_ROW : sta !CS_EV : sta !CS_MEL_PHASE
    lda.w #5 : sta !CS_MAX_EV
    lda.w #!UNIT_STAGE : sta !CS_MEL_BASE
    lda.w #!CHORDS_B_TOK : sta !CS_CH_PTR
    lda.w #0 : sta !CS_CH_OFF
    lda.w #4 : sta !CS_BAR_END
    lda.w #2 : sta !CS_PR_BUF        ; Piano Roll buf 2 = LEAD_B
    inc !CS_STAGE : rts
Stg_W3_Ld_Bars:
    jsr StepMelodyBar
    bcc .r
    ldx.w #!UNIT_STAGE : ldy #$1204 : lda.w #43 : jsr UploadUnitFromSram
    lda !TEL_UNITS_SENT : ora #$0100 : sta !TEL_UNITS_SENT
    inc !CS_STAGE
.r: rts
Stg_W3_Commit:
    lda.w #0 : jsr MlStepPrefix
    ldy.w #!H_SNAP_B : jsr SnapshotH
    inc !CS_STAGE
    lda !COMP_DONE_MASK : ora #$0004 : sta !COMP_DONE_MASK
    rts

; ============================================================================
; v7 W3B (Bars 11.x..17 Act II slack): 2029 Seed C re-seed -> CHORDS_C, BASS_C, LEAD_C
; ============================================================================
Stg_W3B_Init:
    ldx.w #4 : jsr ReseedMinGru      ; Seed C
    inc !CS_STAGE : rts
Stg_W3B_Ch_Tok:
    ldx.w #0 : ldy.w #11 : jsr MlStepSample
    ldx !CS_SUB : sep #$20 : sta.l $7E0000+!CHORDS_C_TOK,x : rep #$20
    inc !CS_SUB : lda !CS_SUB : cmp.w #4 : bcc .r
    ldx.w #!CHORDS_C_TOK : jsr DetokChords
    ldx.w #!UNIT_STAGE : ldy #$1540 : lda.w #6 : jsr UploadUnitFromSram
    lda !TEL_UNITS_SENT : ora #$2000 : sta !TEL_UNITS_SENT
    inc !CS_STAGE
.r: rts
Stg_W3B_Bas_Pre:
    lda.w #99 : jsr MlStepPrefix     ; <ROLE_BASS_A>
    lda #$0000 : sta !CS_SUB : inc !CS_STAGE : rts
Stg_W3B_Bas_Tok:
    ldx.w #16 : ldy.w #31 : jsr MlStepSample
    ldx !CS_SUB : sep #$20 : sta !CS_BASS_TOKS,x : rep #$20
    inc !CS_SUB : lda !CS_SUB : cmp.w #4 : bcc .r
    ldx.w #!CHORDS_C_TOK : jsr DetokBass
    ldx.w #!UNIT_STAGE : ldy #$1554 : lda.w #22 : jsr UploadUnitFromSram
    lda !TEL_UNITS_SENT : ora #$4000 : sta !TEL_UNITS_SENT
    inc !CS_STAGE
.r: rts
Stg_W3B_Ld_Pre:
    lda.w #104 : jsr MlStepPrefix    ; <ROLE_LEAD_A>
    lda #$0000 : sta !CS_BAR : sta !CS_ROW : sta !CS_EV : sta !CS_MEL_PHASE
    lda.w #5 : sta !CS_MAX_EV
    lda.w #!UNIT_STAGE : sta !CS_MEL_BASE
    lda.w #!CHORDS_C_TOK : sta !CS_CH_PTR
    lda.w #0 : sta !CS_CH_OFF
    lda.w #4 : sta !CS_BAR_END
    lda.w #4 : sta !CS_PR_BUF        ; Piano Roll buf 4 = LEAD_C
    inc !CS_STAGE : rts
Stg_W3B_Ld_Bars:
    jsr StepMelodyBar
    bcc .r
    ldx.w #!UNIT_STAGE : ldy #$1598 : lda.w #43 : jsr UploadUnitFromSram
    lda !TEL_UNITS_SENT : ora #$8000 : sta !TEL_UNITS_SENT
    inc !CS_STAGE
.r: rts
Stg_W3B_Commit:
    lda.w #0 : jsr MlStepPrefix
    ldy.w #!H_SNAP_C : jsr SnapshotH
    inc !CS_STAGE
    lda !COMP_DONE_MASK : ora #$0010 : sta !COMP_DONE_MASK
    rts

; ============================================================================
; v7 W4 (Bar 23 FREEZE #2): 4-bar LEAD_LSD via TRUE 128-D h(alpha) LERP + 4-bar OUTRO
; ============================================================================
Stg_W4_Lsd_Pre:
    lda #$0000 : sta !CS_BAR : sta !CS_ROW : sta !CS_EV
    sta.l $7E0000+!PR_COUNTS+6       ; fresh LEAD_LSD Piano Roll buffer (buf 3)
    lda.w #4 : sta !CS_MAX_EV
    lda.w #!UNIT_STAGE : sta !CS_MEL_BASE
    lda.w #!CHORDS_A_TOK : sta !CS_CH_PTR
    lda.w #0 : sta !CS_CH_OFF
    lda.w #3 : sta !CS_PR_BUF        ; Piano Roll buf 3 = LEAD_LSD
    inc !CS_STAGE : rts

; Per LSD bar: h = LERP(h_src1, h_src2), M_TEMP, M_TOK = CHORDS_A[bar]; skip ph0 commit (h overwritten!)
Stg_W4_Lsd_Set:
    lda !CS_BAR : asl a : asl a : asl a : tax ; 8 B per row in LsdLerpTable
    lda.l LsdLerpTable+0,x : sta !TMP2        ; src1 (weight 3 in 75/25)
    lda.l LsdLerpTable+2,x : sta !TMP3        ; src2
    lda.l LsdLerpTable+6,x : sta.l $700000+!M_TEMP
    lda.l LsdLerpTable+4,x : jsr LerpH        ; A = mode (0=50/50, 1=75/25)
    lda !CS_BAR : clc : adc.w #!CHORDS_A_TOK : tax
    lda.l $7E0000,x : and #$00FF : sta.l $700000+!M_TOK
    lda #$0000 : sta !CS_ROW : sta !CS_EV
    lda.w #1 : sta !CS_MEL_PHASE              ; next step samples the pitch directly!
    lda !CS_BAR : inc a : sta !CS_BAR_END
    inc !CS_STAGE : rts

Stg_W4_Lsd_Bar:
    jsr StepMelodyBar
    bcc .r
    lda !CS_BAR : cmp.w #4 : bcs .lsd_done
    dec !CS_STAGE                             ; next LSD bar -> back to LERP set!
    rts
.lsd_done:
    ldx.w #!UNIT_STAGE : ldy #$1288 : lda.w #43 : jsr UploadUnitFromSram
    lda !TEL_UNITS_SENT : ora #$0200 : sta !TEL_UNITS_SENT
    inc !CS_STAGE
.r: rts

LsdLerpTable:
    ;  src1,      src2,      mode, temp
    dw !H_SNAP_C, !H_SNAP_A, 1, 1 ; b24: 0.75*h_C + 0.25*h_A
    dw !H_SNAP_A, !H_SNAP_B, 0, 2 ; b25: 0.50*h_A + 0.50*h_B (psychedelic T=2)
    dw !H_SNAP_B, !H_SNAP_C, 0, 2 ; b26: 0.50*h_B + 0.50*h_C (psychedelic T=2)
    dw !H_SNAP_A, !H_SNAP_C, 1, 1 ; b27: 0.75*h_A + 0.25*h_C

; ---- W4: restore h_A, 4-bar GSU-composed OUTRO (caps 4,3,4,4 over CHORDS_A[0..3] -> $1350) ----
Stg_W4_Out_Pre:
    ldx.w #!H_SNAP_A : jsr RestoreH
    lda.w #1 : sta.l $700000+!M_TEMP
    lda.w #108 : sta.l $700000+!M_TOK         ; <ROLE_OUTRO> (committed by first ph0!)
    ; Reset buf 0 (!PR_BUF_W1) to stream all 4 brand-new GSU-composed OUTRO bars!
    lda #$0000 : sta.l $7E0000+!PR_COUNTS+0
    lda #$0000 : sta !CS_BAR : sta !CS_ROW : sta !CS_EV : sta !CS_MEL_PHASE
    lda.w #4 : sta !CS_MAX_EV
    lda.w #!UNIT_STAGE : sta !CS_MEL_BASE
    lda.w #!CHORDS_A_TOK : sta !CS_CH_PTR
    lda.w #0 : sta !CS_CH_OFF
    lda.w #4 : sta !CS_BAR_END
    lda.w #0 : sta !CS_PR_BUF                 ; Piano Roll buf 0 = OUTRO
    inc !CS_STAGE : rts
Stg_W4_Out_Bars:
    lda.w #4 : sta !CS_MAX_EV
    lda !CS_BAR : cmp.w #1 : bne .ob_go
    lda.w #3 : sta !CS_MAX_EV                 ; Bar 1 cap = 3 ev!
.ob_go:
    jsr StepMelodyBar
    bcc .r
    ; 1. Upload 4-bar GSU-composed OUTRO (128 B = 43 tr) -> ARAM $1350!
    ldx.w #!UNIT_STAGE : ldy #$1350 : lda.w #43 : jsr UploadUnitFromSram
    ; 2. Upload CHORDS_A (16 B = 6 tr) -> ARAM $13D4 (CHORDS_OUTRO slot!)
    ldx.w #!CHORDS_A_TOK : jsr DetokChords
    ldx.w #!UNIT_STAGE : ldy #$13D4 : lda.w #6 : jsr UploadUnitFromSram
    ; 3. Upload BASS_A (64 B = 22 tr) -> ARAM $1084 (BASS_OUTRO slot for Act V!)
    lda !CS_BASSA_TOKS+0 : sta !CS_BASS_TOKS+0
    lda !CS_BASSA_TOKS+2 : sta !CS_BASS_TOKS+2
    ldx.w #!CHORDS_A_TOK : jsr DetokBass
    ldx.w #!UNIT_STAGE : ldy #$1084 : lda.w #22 : jsr UploadUnitFromSram
    lda !TEL_UNITS_SENT : ora #$1C00 : sta !TEL_UNITS_SENT
    inc !CS_STAGE
    lda !COMP_DONE_MASK : ora #$0008 : sta !COMP_DONE_MASK
.r: rts

; ============================================================================
; v7 MinGRU latent-state helpers (65C816, GSU stopped -> SRAM owned by CPU)
; ============================================================================
; ReseedMinGru(X = 2 for Seed B, 4 for Seed C): M_CMD=0 INIT, M_TEMP=1, prime M_TOK=96 (<ROLE_CHORDS_A>)
ReseedMinGru:
    rep #$30
    lda.l V7SeedTable,x : sta.l $700000+!M_SEED
    lda #$0000 : sta.l $700000+!M_CMD
    lda.w #1 : sta.l $700000+!M_TEMP
    jsr RunGsuMinGruOneStep
    rep #$30
    lda.w #96 : sta.l $700000+!M_TOK
    lda #$0000 : sta !CS_SUB
    rts

V7SeedTable:
    dw !V7_SEED_A, !V7_SEED_B, !V7_SEED_C

; SnapshotH(Y = SRAM dst): copy live h0[64]+h1[64] ($70:F600..$F67F) -> dst (128 B)
SnapshotH:
    rep #$30
    phb
    sep #$20 : lda #$70 : pha : plb : rep #$20
    ldx.w #!LLM_H0
    lda.w #64 : sta !TMP0
.sn_lp:
    lda.w $0000,x : sta.w $0000,y
    inx : inx : iny : iny
    dec !TMP0 : bne .sn_lp
    plb
    rts

; RestoreH(X = SRAM src): copy 128 B snapshot -> live h0[64]+h1[64] ($70:F600..$F67F)
RestoreH:
    rep #$30
    phb
    sep #$20 : lda #$70 : pha : plb : rep #$20
    ldy.w #!LLM_H0
    lda.w #64 : sta !TMP0
.rs_lp:
    lda.w $0000,x : sta.w $0000,y
    inx : inx : iny : iny
    dec !TMP0 : bne .rs_lp
    plb
    rts

; LerpH(A = mode, !TMP2 = src1 ptr, !TMP3 = src2 ptr) -> live h ($70:F600..$F67F), bit-exact int8:
;   mode 0: (a + b) >> 1        mode 1: (3a + b) >> 2     (arithmetic shifts = Python floor >>)
LerpH:
    rep #$30
    sta !TMP4
    phb
    sep #$20 : lda #$70 : pha : plb : rep #$20
    ldy #$0000
.lp_lp:
    lda (!TMP2),y : and #$00FF : cmp.w #$0080 : bcc .lp_ap : ora #$FF00
.lp_ap:
    sta !TMP0                                 ; a (sign-extended)
    lda (!TMP3),y : and #$00FF : cmp.w #$0080 : bcc .lp_bp : ora #$FF00
.lp_bp:
    sta !TMP1                                 ; b (sign-extended)
    lda !TMP4 : bne .lp_75
    lda !TMP0 : clc : adc !TMP1
    cmp #$8000 : ror a                        ; >> 1 (arithmetic)
    bra .lp_st
.lp_75:
    lda !TMP0 : asl a : clc : adc !TMP0 : clc : adc !TMP1 ; 3a + b
    cmp #$8000 : ror a : cmp #$8000 : ror a   ; >> 2 (arithmetic)
.lp_st:
    sep #$20 : sta.w !LLM_H0,y : rep #$20
    iny : cpy.w #128 : bne .lp_lp
    plb
    rts

; ============================================================================
; StepMelodyBar: 1 GSU step of melody generation (exact ml/SPEC.md §4.4!)
; Returns Carry = 1 when !CS_BAR reaches !CS_BAR_END, else Carry = 0.
; ============================================================================
StepMelodyBar:
    rep #$30
    lda !CS_MEL_PHASE
    beq .ph_ch
    cmp.w #1 : beq .ph_pitch
    jmp .ph_dur

.ph_ch:
    ; Phase 0: Commit previous token & feed bar's chord token CH[CS_CH_OFF + CS_BAR]!
    lda !CS_CH_OFF : clc : adc !CS_BAR : clc : adc !CS_CH_PTR : tax
    lda.l $7E0000,x : and #$00FF
    jsr MlStepPrefix
    lda.w #1 : sta !CS_MEL_PHASE
    clc : rts

.ph_pitch:
    ; Phase 1: Sample pitch_tok in [56..79]
    ldx.w #56 : ldy.w #79 : jsr MlStepSample
    sta !CS_LAST_PITCH
    lda.w #2 : sta !CS_MEL_PHASE
    clc : rts

.ph_dur:
    ; Phase 2: Sample dur_tok in ([80..85] if REST else [80..95])
    ldx.w #80
    lda !CS_LAST_PITCH : cmp.w #56 : bne .not_rest
    ldy.w #85 : bra .do_dur
.not_rest:
    ldy.w #95
.do_dur:
    jsr MlStepSample
    sec : sbc.w #80 : asl a : tax
    ; Lookup (d, fx) = DUR_FX_TABLE[dur_tok - 80] at $42:ML_VOCAB_OFF+$3C
    lda.l $420000+!ML_VOCAB_OFF+$3C,x
    and #$00FF : sta !TMP0           ; d
    lda.l $420000+!ML_VOCAB_OFF+$3D,x
    and #$00FF : sta !TMP1           ; fx
    lda !CS_LAST_PITCH : cmp.w #56 : bne .fx_ok
    stz !TMP1                        ; REST -> fx = $00
.fx_ok:
    ; rem = 16 - row; if ev == max_ev - 1 -> eff_dur = rem else min(d, rem)
    lda.w #16 : sec : sbc !CS_ROW : sta !TMP2 ; rem
    lda !CS_MAX_EV : dec a : cmp !CS_EV : beq .use_rem
    lda !TMP0 : cmp !TMP2 : bcc .ed_ok
.use_rem:
    lda !TMP2
.ed_ok:
    sta !TMP3                        ; eff_dur (1..16)

    ; Write row `CS_ROW` at CS_MEL_BASE + CS_BAR*32 + CS_ROW*2 (X = SRAM dest!)
    lda !CS_BAR : asl a : asl a : asl a : asl a : asl a
    clc : adc !CS_MEL_BASE
    clc : adc !CS_ROW : clc : adc !CS_ROW : sta !TMP4 ; save SRAM dest
    lda !CS_LAST_PITCH : sec : sbc.w #56 : tax
    sep #$20
    lda.l $420000+!ML_VOCAB_OFF+$24,x ; PITCH_TABLE[pitch_tok - 56]
    ldx !TMP4
    sta.l $700000,x : inx
    lda !TMP1
    sta.l $700000,x : inx
    ; Fill remaining eff_dur - 1 rows with ($00, $00) HOLD
    rep #$20
    lda !TMP3 : dec a : beq .fill_done
    tay
    lda #$0000
.fill_lp:
    sta.l $700000,x : inx : inx
    dey : bne .fill_lp
.fill_done:
    ; Append REAL generated MinGRU melody note (bar, row, pitch, dur) to live Piano Roll buffer !CS_PR_BUF!
    lda !CS_LAST_PITCH : cmp.w #56 : bne + : jmp .pr_skip_rest : +
    lda !CS_PR_BUF : cmp.w #!PR_NBUF : bcc + : jmp .pr_skip_rest : +
    sta.l $7E0000+!PR_TARG_BUF
    lda !CS_BAR : and #$0003 : asl a : asl a : asl a : asl a : clc : adc !CS_ROW
.pr_do:
    sta.l $7E0000+!PR_ARG_POS
    lda !CS_LAST_PITCH : sta.l $7E0000+!PR_ARG_PITCH
    lda !TMP3 : sta.l $7E0000+!PR_ARG_DUR
    jsl $7EA010              ; V5AppendPianoNote -> instant live pop-in on Piano Roll!
.pr_skip_rest:
    ; Advance row += eff_dur, ev += 1
    lda !CS_ROW : clc : adc !TMP3 : sta !CS_ROW
    inc !CS_EV
    lda !CS_ROW : cmp.w #16 : bcc .more_in_bar
    ; Finished bar!
    lda #$0000 : sta !CS_ROW : sta !CS_EV : sta !CS_MEL_PHASE
    inc !CS_BAR
    lda !CS_BAR : cmp !CS_BAR_END : bcs .all_bars_done
    clc : rts
.more_in_bar:
    lda.w #1 : sta !CS_MEL_PHASE
    clc : rts
.all_bars_done:
    sec : rts

; ============================================================================
; Detokenizers (exact ml/SPEC.md §5.1 -> SRAM !UNIT_STAGE = $70:FC00!)
; ============================================================================
; DetokChords(X = WRAM ptr to 4 chord tokens) -> 16 B + 2 pad in !UNIT_STAGE
DetokChords:
    rep #$30
    stx !TMP0
    ldy #$0000               ; output byte offset (0..15)
    lda #$0000 : sta !TMP1   ; bar 0..3
.dc_lp:
    lda !TMP0 : clc : adc !TMP1 : tax
    lda.l $7E0000,x : and #$00FF
    sta !TMP2 : asl a : clc : adc !TMP2 : tax ; ch * 3
    lda.l $420000+!ML_VOCAB_OFF,x ; (arp_xy<<8) | arp_root
    tyx
    sta.l $700000+!UNIT_STAGE,x : inx : inx
    sta.l $700000+!UNIT_STAGE,x : inx : inx
    txy
    inc !TMP1 : lda !TMP1 : cmp.w #4 : bcc .dc_lp
    lda #$0000 : sta.l $700000+!UNIT_STAGE+16
    rts

; DetokBass(X = WRAM ptr to 4 chord tokens, uses !CS_BASS_TOKS) -> 64 B + 2 pad in !UNIT_STAGE
DetokBass:
    rep #$30
    stx !TMP0                ; chord ptr
    ldy #$0000               ; output row 0..63
    stz !TMP1                ; bar b = 0..3
.db_bar:
    lda !TMP0 : clc : adc !TMP1 : tax
    lda.l $7E0000,x : and #$00FF
    sta !TMP2 : asl a : clc : adc !TMP2 : tax ; ch * 3
    lda.l $420000+!ML_VOCAB_OFF+2,x : and #$00FF : sta !TMP3 ; bass_root
    lda.l $420000+!ML_VOCAB_OFF+1,x : and #$00FF             ; arp_xy
    cmp.w #$000C : bne .db_th
    ; For $0C: third = 3 if Am (root==45) else 4
    lda !TMP3 : cmp.w #45 : bne .db_th4
    lda.w #3 : bra .db_th_st
.db_th4:
    lda.w #4 : bra .db_th_st
.db_th:
    lsr a : lsr a : lsr a : lsr a
.db_th_st:
    sta !TMP4                ; third

    ; 4 beats x 4 sub-rows
    stz !TMP5                ; beat 0..3
.db_bt:
    ldx !TMP5
    lda !CS_BASS_TOKS,x : and #$00FF : sec : sbc.w #16
    asl a : asl a : tax      ; (tok - 16) * 4 into BASS_WORDS ($42:ML_VOCAB_OFF+$80)
    lda.w #4 : sta !TMP2
.db_sub:
    lda.l $420000+!ML_VOCAB_OFF+$80,x : and #$00FF
    pha : and #$007F
    beq .db_emit0
    cmp.w #1 : beq .db_emit1
    cmp.w #26 : bne .db_rel
    lda !TMP3 : clc : adc !TMP4 : bra .db_acc
.db_rel:
    sec : sbc.w #2 : clc : adc !TMP3
.db_acc:
    sta.l $7E0000+!PR_T0             ; MainLoop-only scratch (NEVER NMI_T0 -> zero NMI race!)
    pla : and #$0080 : ora.l $7E0000+!PR_T0 : bra .db_wr
.db_emit0:
    pla : lda #$0000 : bra .db_wr
.db_emit1:
    pla : lda #$0001
.db_wr:
    phx : tyx
    sep #$20 : sta.l $700000+!UNIT_STAGE,x : rep #$20
    plx
    iny : inx : dec !TMP2 : bne .db_sub
    inc !TMP5 : lda !TMP5 : cmp.w #4 : bcc .db_bt
    inc !TMP1 : lda !TMP1 : cmp.w #4 : bcs .db_done : jmp .db_bar
.db_done:
    lda #$0000 : sta.l $700000+!UNIT_STAGE+64
    rts

; DetokDrumFill: Decode 4 fill tokens -> !CS_FILL_BUF (16 B) & !UNIT_STAGE (18 B)
DetokDrumFill:
    rep #$30
    ldy #$0000
    stz !TMP0
.df_bt:
    ldx !TMP0
    lda.l $7E0000+!DRUM_FILL_TOK,x : and #$00FF : sec : sbc.w #32
    asl a : asl a : tax
    lda.w #4 : sta !TMP1
.df_sub:
    sep #$20
    lda.l $420000+!ML_VOCAB_OFF+$C0,x
    sta !CS_FILL_BUF,y
    phx : tyx
    sta.l $700000+!UNIT_STAGE,x
    plx
    rep #$20
    iny : inx : dec !TMP1 : bne .df_sub
    inc !TMP0 : lda !TMP0 : cmp.w #4 : bcc .df_bt
    lda #$0000 : sta.l $700000+!UNIT_STAGE+16
    rts

; DetokDrums64: Decode 4 groove words -> 64 B in !UNIT_STAGE (bars 0..2 groove + CRASH on row 0, bar 3 = groove[0..7]+fill[8..15])
DetokDrums64:
    rep #$30
    ; First decode 16-byte groove into !UNIT_STAGE+0..15
    ldy #$0000
    stz !TMP0
.dg_bt:
    ldx !TMP0
    lda !CS_DRUM_TOKS,x : and #$00FF : sec : sbc.w #32
    asl a : asl a : tax
    lda.w #4 : sta !TMP1
.dg_sub:
    sep #$20
    lda.l $420000+!ML_VOCAB_OFF+$C0,x
    phx : tyx
    sta.l $700000+!UNIT_STAGE,x
    plx
    rep #$20
    iny : inx : dec !TMP1 : bne .dg_sub
    inc !TMP0 : lda !TMP0 : cmp.w #4 : bcc .dg_bt

    ; Copy groove to bars 1 (+16), 2 (+32), and first half of bar 3 (+48..55)
    ldx #$0000
.dg_cp:
    lda.l $700000+!UNIT_STAGE,x
    sta.l $700000+!UNIT_STAGE+16,x
    sta.l $700000+!UNIT_STAGE+32,x
    cpx.w #8 : bcs .dg_no3
    sta.l $700000+!UNIT_STAGE+48,x
.dg_no3:
    inx : inx : cpx.w #16 : bne .dg_cp

    ; Copy CS_FILL_BUF[8..15] -> !UNIT_STAGE+56..63
    ldx #$0000
.dg_fl:
    lda !CS_FILL_BUF+8,x
    sta.l $700000+!UNIT_STAGE+56,x
    inx : inx : cpx.w #8 : bne .dg_fl

    ; OR $10 (CRASH) onto row 0!
    sep #$20
    lda.l $700000+!UNIT_STAGE : ora #$10 : sta.l $700000+!UNIT_STAGE
    rep #$20
    lda #$0000 : sta.l $700000+!UNIT_STAGE+64
    rts
