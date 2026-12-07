; ============================================================================
; Sony SPC700 + S-DSP Expressive 8-Voice Symphony Driver (SMUS v2)
; ============================================================================
; Assembled natively via: asar (norom, arch spc700, base $0200)
; Uploaded to ARAM $0200 by 65C816 via Sony IPL Boot ROM ($2140-$2143).
;
; ARAM Memory Map:
;   $0000..$00EF : Zero Page driver state, LFOs, & scratch
;   $00F0..$00FF : SPC700 Hardware I/O ($F1 CTRL, $F2/$F3 DSP, $F4-$F7 IPC, $FA/$FD T0)
;   $0100..$01FF : SPC700 Stack
;   $0200..$0EFF : Driver executable code (~2.5 KB)
;   $0F00..$0F1F : Bar Buffer A (32 B: tokens[0..29], style_id, ai_srcn)
;   $0F20..$0F3F : Bar Buffer B (32 B: tokens[0..29], style_id, ai_srcn)
;   $1000..$107F : S-DSP BRR Sample Directory (DIR=$10, 32 x 4 B)
;   $1080..$127F : Music, Pitch, Vibrato & ADSR Tables (512 B):
;                    $1080..$10AF : CHORD_NOTES[16][3] (48 B)
;                    $10B0..$10EF : ARP_PATTERNS[8][8] (64 B)
;                    $10F0..$10FF : DRUM_BEATS[8][2]   (16 B)
;                    $1100..$117F : STYLE_META[8][16]  (128 B)
;                    $1180..$11DF : SDSP_PITCH[48]     (96 B, uint16 LE, MIDI 40..87)
;                    $11E0..$11E3 : DYN_VOL[4]         (4 B)
;                    $11E4..$11F3 : VIB_LUT[16]        (16 B signed int8 sine)
;                    $1200..$123F : ADSR_TBL[32][2]    (64 B)
;   $1300..$1347 : SRCN 30 (AI_CHOIR_A) — Double-buffered 72 B live SuperFX BRR!
;   $1380..$13C7 : SRCN 31 (AI_CHOIR_B) — Double-buffered 72 B live SuperFX BRR!
;   $1400..$CFFF : 30-Instrument Multi-Cycle SNES Soundfont (~38 KB)
;   $D000..$FFFF : S-DSP Hardware Stereo 8-Tap FIR Echo Ring Buffer (ESA=$D0, 12 KB)
; ============================================================================

asar 1.90
norom
arch spc700

; ---- Zero Page State ($00..$6F) ----
!ZP_ACK_SEQ    = $00    ; last acknowledged 65C816 command sequence on $F4
!ZP_PLAYING    = $01    ; 0=stopped, 1=playing
!ZP_PAUSED     = $02    ; 0=running, 1=paused
!ZP_ACT_BUF    = $03    ; 0=Buf A ($0F00), 1=Buf B ($0F20)
!ZP_BUF_FULL_A = $04    ; 1 if Buf A holds valid bar
!ZP_BUF_FULL_B = $05    ; 1 if Buf B holds valid bar
!ZP_CUR_STEP   = $06    ; next eighth-note step to play (0..8)
!ZP_DISP_STEP  = $07    ; last played eighth-note step (0..7) for HUD
!ZP_TICK_ACC   = $08    ; accumulated 250 Hz Timer 0 ticks within current step
!ZP_STEP_TICKS = $09    ; Timer 0 ticks per eighth note (STYLE_META+1)
!ZP_BAR_CNT    = $0A    ; total bars started (wrapping uint8)
!ZP_UNDERRUN   = $0B    ; latched 1 if bar boundary hit with next buf empty
!ZP_STEP_SEQ   = $0C    ; 3-bit counter incremented on every step trigger
!ZP_VOICE_TRIG = $0D    ; bit0=Lead, bit1=Bass, bit2=Chord, bit3=Drum, bit4=Choir
!ZP_HALF_STEP  = $0E    ; STEP_TICKS >> 1 (exact 16th-note grace midpoint)

!ZP_STYLE      = $10    ; active style_id (0..7)
!ZP_TRANS      = $11    ; signed int8 key transpose (-5..+5)
!ZP_MUTE_MASK  = $12    ; bit0=Lead, bit1=Bass, bit2=Chord, bit3=Drum, bit4=Choir (1=ON)
!ZP_ECHO_MODE  = $13    ; 0=STYLE, 1=CATH, 2=OFF
!ZP_LAST_STYLE = $14    ; last applied echo/tempo style ($FF = force update)
!ZP_LAST_ECHO  = $15    ; last applied echo_mode ($FF = force update)
!ZP_AI_SRCN    = $16    ; active bar's double-buffered AI BRR SRCN (30 or 31)
!ZP_AI_ROLE    = $17    ; active bar's AI_VOICE_ROLE (0..3)

; Current bar pointer & step scratch ($20..$44)
!ZP_BAR_PTR_L  = $20
!ZP_BAR_PTR_H  = $21
!ZP_META_PTR_L = $22
!ZP_META_PTR_H = $23
!ZP_TMP_PTR_L  = $24
!ZP_TMP_PTR_H  = $25

!ZP_KOFF_MASK  = $26
!ZP_KON_MASK   = $27
!ZP_DYN_SCALE  = $28
!ZP_STEP_IDX   = $29    ; 0..7 step being played right now
!ZP_TMP0       = $2A
!ZP_TMP1       = $2B
!ZP_TMP2       = $2C
!ZP_TMP3       = $2D
!ZP_CHORD_ID   = $2E
!ZP_ARP_CMD    = $2F
!ZP_DRUM_MASK  = $30
!ZP_VOL_L      = $31
!ZP_VOL_R      = $32
!ZP_NOTE_MIDI  = $33
!ZP_VOICE_REG  = $34    ; voice << 4
!ZP_SRCN       = $35
!ZP_PITCH_L    = $36
!ZP_PITCH_H    = $37
!ZP_IPC_CMD    = $38
!ZP_IPC_A1     = $39
!ZP_IPC_A2     = $3A
!ZP_IPC_SEQ    = $3B
!ZP_BULK_CNT_L = $3C
!ZP_BULK_CNT_H = $3D
!ZP_CH_NOTE0   = $3E
!ZP_CH_NOTE1   = $3F
!ZP_CH_NOTE2   = $40
!ZP_AI_NOTE    = $41    ; $FF = no choir trigger on this step

; Expressive 16th-Note Lead & Choir Swell State ($48..$63)
!ZP_LEAD_ACT   = $48    ; 1 if Voice 0 is currently sounding
!ZP_LEAD_MIDI  = $49    ; current Voice 0 MIDI note (before transpose)
!ZP_LEAD_EXPR  = $4A    ; current beat expression (0=STR, 1=VIB, 2=GRACE, 3=SLIDE)
!ZP_LEAD_AGE   = $4B    ; 250 Hz ticks since lead attack (clamped 255)
!ZP_GRACE_DONE = $4C    ; 1 once 16th-note grace ornament fired for current step
!ZP_VIB_DIV    = $4D    ; tick divider for ~5.2 Hz vibrato LFO
!ZP_VIB_PHASE  = $4E    ; 0..15 index into VIB_LUT
!ZP_SLIDE_ACT  = $4F    ; 1 while Voice 0 is portamento-sliding to target
!ZP_SLIDE_DIV  = $50    ; tick divider for smooth portamento step
!ZP_LEAD_TGT_L = $51    ; Voice 0 target 14-bit pitch lo
!ZP_LEAD_TGT_H = $52    ; Voice 0 target 14-bit pitch hi
!ZP_LEAD_CUR_L = $53    ; Voice 0 current 14-bit pitch lo
!ZP_LEAD_CUR_H = $54    ; Voice 0 current 14-bit pitch hi
!ZP_LEAD_PRV_L = $55    ; previous Voice 0 pitch lo (for legato slide)
!ZP_LEAD_PRV_H = $56    ; previous Voice 0 pitch hi
!ZP_CHOIR_SW_V = $57    ; current Voice 4 swell volume (for CHOIR_SWELL crescendo)
!ZP_CHOIR_TGT  = $58    ; target Voice 4 swell volume
!ZP_CHOIR_DIV  = $59    ; tick divider for smooth choir crescendo
!ZP_TICKS_NEW  = $5A    ; ticks read from $FD this loop iteration

; ARAM Table Constants
!BAR_BUF_A     = $0F00
!BAR_BUF_B     = $0F20
!CHORD_NOTES   = $1080
!ARP_PATTERNS  = $10B0
!DRUM_BEATS    = $10F0
!STYLE_META    = $1100
!SDSP_PITCH    = $1180
!DYN_VOL       = $11E0
!VIB_LUT       = $11E4
!ADSR_TBL      = $1200

org $0000
base $0200

SpcEntry:
    clrp
    mov x, #$EF
    mov sp, x

    ; Clear Zero Page $00..$6F
    mov a, #$00
    mov x, #$00
.clr_zp:
    mov $00+x, a
    inc x
    cmp x, #$70
    bne .clr_zp

    mov !ZP_MUTE_MASK, #$1F      ; all 5 tracks (Lead/Bass/Chord/Drum/Choir) ON
    mov !ZP_LAST_STYLE, #$FF
    mov !ZP_LAST_ECHO, #$FF
    mov !ZP_STEP_TICKS, #62      ; default 120 BPM
    mov !ZP_HALF_STEP, #31
    mov !ZP_AI_SRCN, #30

    ; ---- Initialize S-DSP cleanly ----
    mov $f2, #$6C : mov $f3, #$E0  ; FLG: soft reset + mute + echo disable
    mov $f2, #$6C : mov $f3, #$60  ; FLG: clear reset, keep mute + echo disable
    mov $f2, #$5C : mov $f3, #$FF  ; KOFF all voices
    mov $f2, #$4C : mov $f3, #$00  ; KON none
    mov $f2, #$2D : mov $f3, #$00  ; PMON off
    mov $f2, #$3D : mov $f3, #$00  ; NON off
    mov $f2, #$5D : mov $f3, #$10  ; DIR = $1000
    mov $f2, #$6D : mov $f3, #$D0  ; ESA = $D000 (12 KB echo ring buffer)
    mov $f2, #$7D : mov $f3, #$03  ; EDL = 3 (48 ms)

    ; Zero S-DSP echo ring buffer ($D000..$FFFF, 48 pages)
    mov !ZP_TMP_PTR_L, #$00
    mov !ZP_TMP_PTR_H, #$D0
    mov a, #$00
.clr_echo_pg:
    mov y, #$00
.clr_echo_lp:
    mov (!ZP_TMP_PTR_L)+y, a
    dbnz y, .clr_echo_lp
    inc !ZP_TMP_PTR_H
    bne .clr_echo_pg

    ; Master Volume & warm studio 8-tap low-pass SNES FIR filter (sum = 127)
    mov $f2, #$0C : mov $f3, #$48  ; MVOLL (0.00% clipping across all 8 styles + deep Water echo!)
    mov $f2, #$1C : mov $f3, #$48  ; MVOLR
    mov $f2, #$0F : mov $f3, #8    ; C0
    mov $f2, #$1F : mov $f3, #18   ; C1
    mov $f2, #$2F : mov $f3, #28   ; C2
    mov $f2, #$3F : mov $f3, #32   ; C3
    mov $f2, #$4F : mov $f3, #24   ; C4
    mov $f2, #$5F : mov $f3, #12   ; C5
    mov $f2, #$6F : mov $f3, #4    ; C6
    mov $f2, #$7F : mov $f3, #1    ; C7

    call ApplyEchoSettings
    mov $f2, #$5C : mov $f3, #$00
    mov $f2, #$6C : mov $f3, #$00  ; FLG: unmute, echo write enabled!

    ; Start Timer 0 at 250 Hz (8000 Hz / 32 = 250 Hz = 4.0 ms/tick)
    mov $f1, #$00
    mov $fa, #32
    mov $f1, #$01                  ; Enable Timer 0, IPL ROM off
    mov a, $fd                     ; Clear initial T0OUT

    ; Wait until 65C816 has cleared $2140 to $00, then publish ready ($f4 = $00)!
.wait_host_clr:
    mov a, $f4
    bne .wait_host_clr
    call PublishStatus
    mov $f4, #$00

; ============================================================================
; MAIN AUTONOMOUS SPC700 LOOP (IPC Poll + 250 Hz Timer 0 + 16th Expression!)
; ============================================================================
MainLoop:
    ; 1. Check 65C816 IPC command on $F4 (double-read stability check)
    mov a, $f4
    cmp a, !ZP_ACK_SEQ
    beq .no_ipc
    mov !ZP_IPC_SEQ, a
.wait_stable_f4:
    mov a, $f4
    cmp a, !ZP_IPC_SEQ
    beq .got_ipc
    mov !ZP_IPC_SEQ, a
    bra .wait_stable_f4
.got_ipc:
    call HandleIpcCmd

.no_ipc:
    ; 2. Read Timer 0 4-bit tick counter ($FD)
    mov a, $fd
    beq MainLoop

    ; If not playing or paused, ignore ticks
    mov y, !ZP_PLAYING
    beq MainLoop
    mov y, !ZP_PAUSED
    bne MainLoop

    mov !ZP_TICKS_NEW, a

    ; Process 1 tick at a time so 16th-note Grace/Vibrato/Slide are sample-accurate!
.per_tick_lp:
    inc !ZP_TICK_ACC
    mov a, !ZP_TICK_ACC
    cmp a, !ZP_STEP_TICKS
    bcc .do_substep
    setc
    sbc a, !ZP_STEP_TICKS
    mov !ZP_TICK_ACC, a
    call AdvanceSequencer
    call PublishStatus
    bra .next_tick
.do_substep:
    call UpdateExpressionTick
.next_tick:
    dbnz !ZP_TICKS_NEW, .per_tick_lp
    jmp MainLoop

; ============================================================================
; PublishStatus: Write live status telemetry to $F5, $F6, $F7 (non-blocking)
;   $F5: bit0..2=disp_step, bit3=act_buf, bit4=fullA, bit5=fullB, bit6=play, bit7=underrun
;   $F6: bar_cnt
;   $F7: (step_seq[0..2] << 5) | voice_trig_mask[0..4] (L,B,C,D,Choir)
; ============================================================================
PublishStatus:
    mov a, !ZP_DISP_STEP
    and a, #$07
    mov y, !ZP_ACT_BUF
    beq .ps_no_b
    or a, #$08
.ps_no_b:
    mov y, !ZP_BUF_FULL_A
    beq .ps_no_fa
    or a, #$10
.ps_no_fa:
    mov y, !ZP_BUF_FULL_B
    beq .ps_no_fb
    or a, #$20
.ps_no_fb:
    mov y, !ZP_PLAYING
    beq .ps_no_pl
    mov y, !ZP_PAUSED
    bne .ps_no_pl
    or a, #$40
.ps_no_pl:
    mov y, !ZP_UNDERRUN
    beq .ps_no_ur
    or a, #$80
.ps_no_ur:
    mov $f5, a
    mov $f6, !ZP_BAR_CNT
    mov a, !ZP_STEP_SEQ
    asl a : asl a : asl a : asl a : asl a
    or a, !ZP_VOICE_TRIG
    mov $f7, a
    ret

; ============================================================================
; HandleIpcCmd: Execute command in $F5 (args in $F6, $F7), echo seq on $F4
;   Cmd $01 = SET_CTRL: $F6 = mute[0..4] | (echo<<5)[5..6] | (pause<<7), $F7 = trans
;   Cmd $02 = UPLOAD_BUF_A (16 x 2 B -> $0F00)
;   Cmd $03 = UPLOAD_BUF_B (16 x 2 B -> $0F20)
;   Cmd $04 = RESET_STREAM
;   Cmd $05 = UPLOAD_BULK ($F6/$F7 = ARAM dst; next pkt $F5/$F6 = 16-bit triplet count;
;             then N x 3 B on $F5/$F6/$F7! Used for 38 KB Soundfont & 72 B AI BRR!)
; ============================================================================
HandleIpcCmd:
    mov !ZP_IPC_CMD, $f5
    mov !ZP_IPC_A1, $f6
    mov !ZP_IPC_A2, $f7

    mov a, !ZP_IPC_CMD
    cmp a, #$01 : beq .cmd_ctrl
    cmp a, #$02 : beq .go_up_a
    cmp a, #$03 : beq .go_up_b
    cmp a, #$04 : beq .go_reset
    cmp a, #$05 : beq .go_bulk
    jmp .cmd_ack_done
.go_up_a:
    jmp .cmd_up_a
.go_up_b:
    jmp .cmd_up_b
.go_reset:
    jmp .cmd_reset
.go_bulk:
    jmp .cmd_bulk

.cmd_ctrl:
    mov a, !ZP_IPC_A1
    and a, #$1F
    mov !ZP_MUTE_MASK, a
    mov a, !ZP_IPC_A1
    lsr a : lsr a : lsr a : lsr a : lsr a
    and a, #$03
    mov !ZP_ECHO_MODE, a
    mov a, !ZP_IPC_A1
    and a, #$80
    beq .ctrl_unpause
    mov a, !ZP_PAUSED
    bne .ctrl_tr
    mov !ZP_PAUSED, #$01
    mov $f2, #$5C : mov $f3, #$FF
    call WaitDspTwoSamples
    mov $f2, #$5C : mov $f3, #$00
    bra .ctrl_tr
.ctrl_unpause:
    mov !ZP_PAUSED, #$00
.ctrl_tr:
    mov !ZP_TRANS, !ZP_IPC_A2
    call ApplyEchoSettings
    jmp .cmd_ack_done

.cmd_reset:
    mov !ZP_PLAYING, #$00
    mov !ZP_PAUSED, #$00
    mov !ZP_ACT_BUF, #$00
    mov !ZP_BUF_FULL_A, #$00
    mov !ZP_BUF_FULL_B, #$00
    mov !ZP_CUR_STEP, #$00
    mov !ZP_DISP_STEP, #$00
    mov !ZP_TICK_ACC, #$00
    mov !ZP_BAR_CNT, #$00
    mov !ZP_UNDERRUN, #$00
    mov !ZP_LEAD_ACT, #$00
    mov !ZP_SLIDE_ACT, #$00
    mov !ZP_LEAD_PRV_L, #$00
    mov !ZP_LEAD_PRV_H, #$00
    mov !ZP_CHOIR_TGT, #$00
    mov $f2, #$5C : mov $f3, #$FF
    call WaitDspTwoSamples
    mov $f2, #$5C : mov $f3, #$00
    jmp .cmd_ack_done

.cmd_up_a:
    mov !ZP_TMP_PTR_L, #$00
    mov !ZP_TMP_PTR_H, #$0F
    call ReceiveBar32
    mov !ZP_BUF_FULL_A, #$01
    mov a, !ZP_PLAYING
    bne .up_done
    mov !ZP_ACT_BUF, #$00
    mov !ZP_CUR_STEP, #$00
    mov !ZP_DISP_STEP, #$00
    mov !ZP_TICK_ACC, #$00
    mov !ZP_PLAYING, #$01
    mov !ZP_BAR_CNT, #$01
    call LoadActiveBarHeader
    call PlayCurrentStep
    inc !ZP_CUR_STEP
    bra .up_done

.cmd_up_b:
    mov !ZP_TMP_PTR_L, #$20
    mov !ZP_TMP_PTR_H, #$0F
    call ReceiveBar32
    mov !ZP_BUF_FULL_B, #$01
    bra .up_done

.cmd_bulk:
    ; Fast 3-byte-per-handshake ARAM upload!
    mov !ZP_TMP_PTR_L, !ZP_IPC_A1
    mov !ZP_TMP_PTR_H, !ZP_IPC_A2
    call ReceiveBulk3
    bra .up_done

.cmd_ack_done:
    call PublishStatus
    mov a, !ZP_IPC_SEQ
    mov !ZP_ACK_SEQ, a
    mov $f4, a
    ret

.up_done:
    call PublishStatus
    mov a, !ZP_ACK_SEQ
    mov $f4, a
    ret

; ReceiveBar32: Ack header seq, then receive 16 x 2 B ($F6,$F7) into (!ZP_TMP_PTR)
ReceiveBar32:
    mov a, !ZP_IPC_SEQ
    mov !ZP_ACK_SEQ, a
    mov $f4, a
    mov y, #$00
.rx_lp:
    mov a, $f4
    cmp a, !ZP_ACK_SEQ
    beq .rx_lp
    mov !ZP_IPC_SEQ, a
.rx_stab:
    mov a, $f4
    cmp a, !ZP_IPC_SEQ
    beq .rx_got
    mov !ZP_IPC_SEQ, a
    bra .rx_stab
.rx_got:
    mov a, $f6
    mov (!ZP_TMP_PTR_L)+y, a
    inc y
    mov a, $f7
    mov (!ZP_TMP_PTR_L)+y, a
    inc y
    mov a, !ZP_IPC_SEQ
    mov !ZP_ACK_SEQ, a
    cmp y, #32
    beq .rx_fin
    mov $f4, a
    bra .rx_lp
.rx_fin:
    ret

; ReceiveBulk3: Ack dst header, read 16-bit triplet count ($F5/$F6), then N x 3 B!
ReceiveBulk3:
    mov a, !ZP_IPC_SEQ
    mov !ZP_ACK_SEQ, a
    mov $f4, a
.rb_wait_cnt:
    mov a, $f4
    cmp a, !ZP_ACK_SEQ
    beq .rb_wait_cnt
    mov !ZP_IPC_SEQ, a
.rb_stab_cnt:
    mov a, $f4
    cmp a, !ZP_IPC_SEQ
    beq .rb_got_cnt
    mov !ZP_IPC_SEQ, a
    bra .rb_stab_cnt
.rb_got_cnt:
    mov !ZP_BULK_CNT_L, $f5
    mov !ZP_BULK_CNT_H, $f6
    mov a, !ZP_IPC_SEQ
    mov !ZP_ACK_SEQ, a
    mov a, !ZP_BULK_CNT_L
    or a, !ZP_BULK_CNT_H
    beq .rb_done
    mov a, !ZP_ACK_SEQ
    mov $f4, a
    mov y, #$00
.rb_lp:
    mov a, $f4
    cmp a, !ZP_ACK_SEQ
    beq .rb_lp
    mov !ZP_IPC_SEQ, a
.rb_stab:
    mov a, $f4
    cmp a, !ZP_IPC_SEQ
    beq .rb_got
    mov !ZP_IPC_SEQ, a
    bra .rb_stab
.rb_got:
    ; Write 3 bytes ($F5, $F6, $F7) sequentially to (!ZP_TMP_PTR)
    mov a, $f5 : mov (!ZP_TMP_PTR_L)+y, a
    inc !ZP_TMP_PTR_L : bne .rb_i1 : inc !ZP_TMP_PTR_H
.rb_i1:
    mov a, $f6 : mov (!ZP_TMP_PTR_L)+y, a
    inc !ZP_TMP_PTR_L : bne .rb_i2 : inc !ZP_TMP_PTR_H
.rb_i2:
    mov a, $f7 : mov (!ZP_TMP_PTR_L)+y, a
    inc !ZP_TMP_PTR_L : bne .rb_i3 : inc !ZP_TMP_PTR_H
.rb_i3:
    mov a, !ZP_IPC_SEQ
    mov !ZP_ACK_SEQ, a
    ; Decrement 16-bit triplet counter
    mov a, !ZP_BULK_CNT_L
    bne .rb_dec_lo
    dec !ZP_BULK_CNT_H
.rb_dec_lo:
    dec !ZP_BULK_CNT_L
    mov a, !ZP_BULK_CNT_L
    or a, !ZP_BULK_CNT_H
    beq .rb_done
    mov a, !ZP_ACK_SEQ
    mov $f4, a
    bra .rb_lp
.rb_done:
    ret

; ============================================================================
; UpdateExpressionTick: 250 Hz 16th-Note Grace Run, Portamento Slide, Vibrato,
;                       and Cathedral Choir Swell Crescendo!
; ============================================================================
UpdateExpressionTick:
    ; 1. Choir Swell Crescendo (Voice 4 when AI_VOICE_ROLE == 3)
    mov a, !ZP_CHOIR_TGT
    beq .ue_lead
    mov a, !ZP_CHOIR_SW_V
    cmp a, !ZP_CHOIR_TGT
    bcs .ue_lead
    inc !ZP_CHOIR_DIV
    mov a, !ZP_CHOIR_DIV
    and a, #$03                  ; nudge every 16 ms
    bne .ue_lead
    mov a, !ZP_CHOIR_SW_V
    clrc : adc a, #$03
    cmp a, !ZP_CHOIR_TGT
    bcc .sw_ok
    mov a, !ZP_CHOIR_TGT
.sw_ok:
    mov !ZP_CHOIR_SW_V, a
    ; Write Voice 4 stereo vol (L = vol, R = vol * 7/8)
    mov $f2, #$40 : mov $f3, a
    mov !ZP_TMP0, a
    lsr a : lsr a : lsr a
    mov !ZP_TMP1, a
    mov a, !ZP_TMP0 : setc : sbc a, !ZP_TMP1
    mov $f2, #$41 : mov $f3, a

.ue_lead:
    mov a, !ZP_LEAD_ACT
    bne .ue_l_go
    ret
.ue_l_go:
    ; Increment lead note age (clamp at 255)
    mov a, !ZP_LEAD_AGE
    cmp a, #$FF
    beq .ue_age_ok
    inc !ZP_LEAD_AGE
.ue_age_ok:

    ; 2. Smooth 16th-Note Portamento Slide (LEAD_EXPR == 3: SLIDE_SWELL)
    mov a, !ZP_SLIDE_ACT
    beq .ue_chk_grace
    inc !ZP_SLIDE_DIV
    mov a, !ZP_SLIDE_DIV
    and a, #$01                  ; update pitch every 8 ms!
    bne .ue_chk_grace
    ; cur += (tgt - cur) >> 2 (16-bit signed diff)
    setc
    mov a, !ZP_LEAD_TGT_L : sbc a, !ZP_LEAD_CUR_L : mov !ZP_TMP0, a
    mov a, !ZP_LEAD_TGT_H : sbc a, !ZP_LEAD_CUR_H : mov !ZP_TMP1, a
    ; Arithmetic shift right by 2 on (TMP1:TMP0)
    mov a, !ZP_TMP1 : asl a      ; carry = sign bit
    ror !ZP_TMP1 : ror !ZP_TMP0
    mov a, !ZP_TMP1 : asl a
    ror !ZP_TMP1 : ror !ZP_TMP0
    ; If delta == 0, snap directly to target and finish slide!
    mov a, !ZP_TMP0 : or a, !ZP_TMP1
    beq .sl_snap
    clrc
    mov a, !ZP_LEAD_CUR_L : adc a, !ZP_TMP0 : mov !ZP_LEAD_CUR_L, a
    mov a, !ZP_LEAD_CUR_H : adc a, !ZP_TMP1 : mov !ZP_LEAD_CUR_H, a
    bra .sl_write
.sl_snap:
    mov !ZP_LEAD_CUR_L, !ZP_LEAD_TGT_L
    mov !ZP_LEAD_CUR_H, !ZP_LEAD_TGT_H
    mov !ZP_SLIDE_ACT, #$00
.sl_write:
    mov $f2, #$02 : mov $f3, !ZP_LEAD_CUR_L
    mov $f2, #$03 : mov $f3, !ZP_LEAD_CUR_H
    ret

.ue_chk_grace:
    ; 3. 16th-Note Grace / Passing Run (LEAD_EXPR == 2: GRACE_RUN on even 8th step!)
    mov a, !ZP_LEAD_EXPR
    cmp a, #$02
    bne .ue_chk_vib
    mov a, !ZP_GRACE_DONE
    bne .ue_ret_fast
    mov a, !ZP_STEP_IDX
    and a, #$01
    bne .ue_ret_fast             ; fire on 2nd 16th of beat (step 0,2,4,6)
    mov a, !ZP_TICK_ACC
    cmp a, !ZP_HALF_STEP
    bcc .ue_ret_fast
    mov !ZP_GRACE_DONE, #$01
    ; Peek next step lead token bar[18 + step + 1]
    mov a, !ZP_STEP_IDX
    clrc : adc a, #19
    mov y, a
    mov a, (!ZP_BAR_PTR_L)+y
    cmp a, #66                   ; >= 66 is a pitched lead note (MIDI = tok - 7)
    bcc .gr_upper
    setc : sbc a, #7             ; next_midi
    ; midpoint = (cur_midi + next_midi) >> 1
    clrc : adc a, !ZP_LEAD_MIDI
    ror a
    cmp a, !ZP_LEAD_MIDI
    bne .gr_apply
.gr_upper:
    mov a, !ZP_LEAD_MIDI
    clrc : adc a, #2             ; diatonic upper passing grace +2 semitones!
.gr_apply:
    ; Legato grace pitch shift on Voice 0 (smooth hammer-on, zero KOFF click!)
    mov !ZP_NOTE_MIDI, a
    call ComputeMelodicPitch
    mov !ZP_LEAD_CUR_L, !ZP_PITCH_L
    mov !ZP_LEAD_CUR_H, !ZP_PITCH_H
    mov $f2, #$02 : mov $f3, !ZP_PITCH_L
    mov $f2, #$03 : mov $f3, !ZP_PITCH_H
.ue_ret_fast:
    ret

.ue_chk_vib:
    ; 4. Delayed ~5.5 Hz Expressive Vibrato LFO (LEAD_EXPR == 1: VIBRATO)
    mov a, !ZP_LEAD_EXPR
    cmp a, #$01
    bne .ue_ret_fast
    mov a, !ZP_LEAD_AGE
    cmp a, #14                   ; 56 ms expressive onset delay!
    bcc .ue_ret_fast
    inc !ZP_VIB_DIV
    mov a, !ZP_VIB_DIV
    cmp a, #$03                  ; 250 / (3 * 16) = 5.21 Hz concert vibrato!
    bcc .ue_ret_fast
    mov !ZP_VIB_DIV, #$00
    mov a, !ZP_VIB_PHASE
    inc a : and a, #$0F
    mov !ZP_VIB_PHASE, a
    mov x, a
    mov a, !VIB_LUT+x            ; signed int8 (-22..+22)
    mov !ZP_TMP2, a              ; save sign
    bpl .vb_pos
    eor a, #$FF : inc a          ; abs(vib)
.vb_pos:
    ; delta = (abs(vib) * LEAD_TGT_H) >> 3  (~+-18.5 cents pitch-proportional!)
    mov y, !ZP_LEAD_TGT_H
    mul ya                       ; YA = abs(vib) * pitch_hi
    ; Soft fade-in for age 14..26 (extra >> 1)
    mov !ZP_TMP0, a
    mov !ZP_TMP1, y
    lsr !ZP_TMP1 : ror !ZP_TMP0
    lsr !ZP_TMP1 : ror !ZP_TMP0
    lsr !ZP_TMP1 : ror !ZP_TMP0
    mov a, !ZP_LEAD_AGE
    cmp a, #26
    bcs .vb_full
    lsr !ZP_TMP1 : ror !ZP_TMP0
.vb_full:
    mov a, !ZP_TMP2
    bmi .vb_sub
    clrc
    mov a, !ZP_LEAD_TGT_L : adc a, !ZP_TMP0 : mov !ZP_TMP0, a
    mov a, !ZP_LEAD_TGT_H : adc a, !ZP_TMP1 : mov !ZP_TMP1, a
    bra .vb_wr
.vb_sub:
    setc
    mov a, !ZP_LEAD_TGT_L : sbc a, !ZP_TMP0 : mov !ZP_TMP0, a
    mov a, !ZP_LEAD_TGT_H : sbc a, !ZP_TMP1 : mov !ZP_TMP1, a
.vb_wr:
    mov $f2, #$02 : mov $f3, !ZP_TMP0
    mov $f2, #$03 : mov $f3, !ZP_TMP1
    ret

; ============================================================================
; AdvanceSequencer: Called every eighth-note tick (step 0..7, flip on 8)
; ============================================================================
AdvanceSequencer:
    mov a, !ZP_CUR_STEP
    cmp a, #$08
    bcc .play_now

    ; End of bar! Clear finished buffer flag and flip to alternate buffer!
    mov a, !ZP_ACT_BUF
    bne .fin_b
    mov !ZP_BUF_FULL_A, #$00
    mov a, !ZP_BUF_FULL_B
    beq .do_underrun
    mov !ZP_ACT_BUF, #$01
    bra .start_new_bar
.fin_b:
    mov !ZP_BUF_FULL_B, #$00
    mov a, !ZP_BUF_FULL_A
    beq .do_underrun
    mov !ZP_ACT_BUF, #$00

.start_new_bar:
    inc !ZP_BAR_CNT
    mov !ZP_CUR_STEP, #$00
    call LoadActiveBarHeader

.play_now:
    call PlayCurrentStep
    inc !ZP_CUR_STEP
    ret

.do_underrun:
    mov !ZP_UNDERRUN, #$01
    ret

; ============================================================================
; LoadActiveBarHeader: Set !ZP_BAR_PTR, style, tempo, echo, dynamics, AI SRCN
; ============================================================================
LoadActiveBarHeader:
    mov a, !ZP_ACT_BUF
    bne .hdr_b
    mov !ZP_BAR_PTR_L, #$00
    bra .hdr_ptr
.hdr_b:
    mov !ZP_BAR_PTR_L, #$20
.hdr_ptr:
    mov !ZP_BAR_PTR_H, #$0F

    ; Read style_id (byte 30) & double-buffered AI BRR SRCN (byte 31 = 30 or 31)
    mov y, #30
    mov a, (!ZP_BAR_PTR_L)+y
    and a, #$07
    mov !ZP_STYLE, a

    mov y, #31
    mov a, (!ZP_BAR_PTR_L)+y
    cmp a, #30
    beq .ai_srcn_ok
    cmp a, #31
    beq .ai_srcn_ok
    mov a, #30
.ai_srcn_ok:
    mov !ZP_AI_SRCN, a

    ; Read AI_VOICE_ROLE from bar[5] - 36 (0..3)
    mov y, #$05
    mov a, (!ZP_BAR_PTR_L)+y
    setc : sbc a, #36
    and a, #$03
    mov !ZP_AI_ROLE, a

    ; Compute !ZP_META_PTR = $1100 + style * 16
    mov a, !ZP_STYLE
    asl a : asl a : asl a : asl a
    mov !ZP_META_PTR_L, a
    mov !ZP_META_PTR_H, #$11

    ; Update tempo ticks_250hz (STYLE_META + 1) and HALF_STEP
    mov y, #$01
    mov a, (!ZP_META_PTR_L)+y
    mov !ZP_STEP_TICKS, a
    lsr a
    mov !ZP_HALF_STEP, a

    ; Update DYN_VOL scale from bar[3] - 24
    mov y, #$03
    mov a, (!ZP_BAR_PTR_L)+y
    setc : sbc a, #24
    and a, #$03
    mov x, a
    mov a, !DYN_VOL+x
    mov !ZP_DYN_SCALE, a

    call ApplyEchoSettings
    ret

; ============================================================================
; ApplyEchoSettings: Configure S-DSP EFB, EDL, EVOLL, EVOLR, EON
; ============================================================================
ApplyEchoSettings:
    mov a, !ZP_STYLE
    cmp a, !ZP_LAST_STYLE
    bne .do_echo
    mov a, !ZP_ECHO_MODE
    cmp a, !ZP_LAST_ECHO
    bne .do_echo
    ret
.do_echo:
    mov !ZP_LAST_STYLE, !ZP_STYLE
    mov !ZP_LAST_ECHO, !ZP_ECHO_MODE

    mov a, !ZP_ECHO_MODE
    cmp a, #$02 : beq .echo_off
    cmp a, #$01 : beq .echo_cath

    ; Mode 0: STYLE default from STYLE_META[style] ($1100 + style*16)
    mov a, !ZP_STYLE
    asl a : asl a : asl a : asl a
    mov !ZP_TMP_PTR_L, a
    mov !ZP_TMP_PTR_H, #$11
    mov y, #$05
    mov a, (!ZP_TMP_PTR_L)+y       ; echo_fb
    mov $f2, #$0D : mov $f3, a
    mov y, #$06
    mov a, (!ZP_TMP_PTR_L)+y       ; echo_delay (2..5)
    mov $f2, #$7D : mov $f3, a
    mov y, #$07
    mov a, (!ZP_TMP_PTR_L)+y       ; echo_vol
    setc : sbc a, #$06
    bcs .evl_ok
    mov a, #$08
.evl_ok:
    mov $f2, #$2C : mov $f3, a     ; EVOLL
    setc : sbc a, #$04
    bcs .evr_ok
    mov a, #$00
.evr_ok:
    mov $f2, #$3C : mov $f3, a     ; EVOLR
    mov $f2, #$4D : mov $f3, #$DD  ; EON: Lead(0), Chords(2,3), AI Choir(4), Snare/Hat(6,7)
    ret

.echo_cath:
    mov $f2, #$0D : mov $f3, #78   ; lush cathedral EFB
    mov $f2, #$7D : mov $f3, #$06  ; EDL = 6 (96 ms, 12 KB)
    mov $f2, #$2C : mov $f3, #54   ; EVOLL
    mov $f2, #$3C : mov $f3, #50   ; EVOLR
    mov $f2, #$4D : mov $f3, #$DD
    ret

.echo_off:
    mov $f2, #$0D : mov $f3, #$00
    mov $f2, #$2C : mov $f3, #$00
    mov $f2, #$3C : mov $f3, #$00
    mov $f2, #$4D : mov $f3, #$00
    ret

; ============================================================================
; PlayCurrentStep: Decode all 5 tracks for !ZP_CUR_STEP (0..7) -> S-DSP V0..V7
; ============================================================================
PlayCurrentStep:
    mov a, !ZP_CUR_STEP
    mov !ZP_STEP_IDX, a
    mov !ZP_DISP_STEP, a
    inc !ZP_STEP_SEQ
    mov !ZP_VOICE_TRIG, #$00
    mov !ZP_KOFF_MASK, #$00
    mov !ZP_KON_MASK, #$00
    mov !ZP_GRACE_DONE, #$00

    ; Sync bar & style metadata pointers
    mov a, !ZP_ACT_BUF
    bne .ps_b
    mov !ZP_BAR_PTR_L, #$00
    bra .ps_p
.ps_b:
    mov !ZP_BAR_PTR_L, #$20
.ps_p:
    mov !ZP_BAR_PTR_H, #$0F

    mov a, !ZP_STYLE
    asl a : asl a : asl a : asl a
    mov !ZP_META_PTR_L, a
    mov !ZP_META_PTR_H, #$11

    ; Load current beat's LEAD_EXPR from bar[26 + (step >> 1)] - 92
    mov a, !ZP_STEP_IDX
    lsr a
    clrc : adc a, #26
    mov y, a
    mov a, (!ZP_BAR_PTR_L)+y
    setc : sbc a, #92
    and a, #$03
    mov !ZP_LEAD_EXPR, a

    ; ---- PASS 1: Determine KOFF mask for all 8 voices ----
    ; 1a. Lead (Voice 0): bar[18 + step] (64=HOLD, 65=REST, 66..91=MIDI 59..84)
    mov a, !ZP_STEP_IDX
    clrc : adc a, #18
    mov y, a
    mov a, (!ZP_BAR_PTR_L)+y
    cmp a, #64                     ; 64 = HOLD
    beq .p1_bass
    ; REST (65) or new NOTE -> KOFF Voice 0
    or !ZP_KOFF_MASK, #$01
    cmp a, #65
    bne .p1_bass
    mov !ZP_LEAD_ACT, #$00
    mov !ZP_SLIDE_ACT, #$00

.p1_bass:
    ; 1b. Bass (Voice 1): bar[10 + step] (48=HOLD, 49=REST, 50..63=MIDI 40..53)
    mov a, !ZP_STEP_IDX
    clrc : adc a, #10
    mov y, a
    mov a, (!ZP_BAR_PTR_L)+y
    cmp a, #48                     ; 48 = HOLD
    beq .p1_chord
    or !ZP_KOFF_MASK, #$02

.p1_chord:
    ; 1c. Chords (V2, V3, plus V4 only when AI_VOICE_ROLE == 0!)
    call ComputeChordCmd
    mov a, !ZP_ARP_CMD
    cmp a, #$10                    ; HOLD
    beq .p1_choir
    or !ZP_KOFF_MASK, #$0C         ; KOFF V2 & V3
    mov a, !ZP_AI_ROLE
    bne .p1_choir
    or !ZP_KOFF_MASK, #$10         ; V4 assists chord when AI Choir OFF

.p1_choir:
    ; 1d. Live AI BRR Choir (Voice 4)
    call ComputeAiChoirNote        ; sets !ZP_AI_NOTE ($FF = hold, $FE = release, else MIDI)
    mov a, !ZP_AI_NOTE
    cmp a, #$FF                    ; HOLD
    beq .p1_drums
    or !ZP_KOFF_MASK, #$10
    cmp a, #$FE                    ; OFF / release
    bne .p1_drums
    mov !ZP_CHOIR_TGT, #$00

.p1_drums:
    ; 1e. Drums (V5, V6, V7): DRUM_BEATS[bar[6+(step>>1)]-40][step&1]
    call ComputeDrumMask
    mov a, !ZP_DRUM_MASK
    beq .do_koff_pulse
    and a, #$01
    beq .p1_d2
    or !ZP_KOFF_MASK, #$20         ; V5 Kick
.p1_d2:
    mov a, !ZP_DRUM_MASK
    and a, #$32                    ; Snare ($02), Tom ($10), or Rimshot ($20)
    beq .p1_d3
    or !ZP_KOFF_MASK, #$40         ; V6 Snare/Tom/Rim
    mov a, !ZP_DRUM_MASK
    and a, #$12
    cmp a, #$12                    ; Both Snare+Tom -> also steal V5!
    bne .p1_d3
    or !ZP_KOFF_MASK, #$20
.p1_d3:
    mov a, !ZP_DRUM_MASK
    and a, #$0C                    ; Hat ($04) or Crash ($08)
    beq .do_koff_pulse
    or !ZP_KOFF_MASK, #$80         ; V7 Hat/Crash

.do_koff_pulse:
    mov a, !ZP_KOFF_MASK
    beq .pass2_setup
    mov $f2, #$5C : mov $f3, a
    call WaitDspTwoSamples
    mov $f2, #$5C : mov $f3, #$00

; ---- PASS 2: Program S-DSP Voice Registers & Build KON Mask ----
.pass2_setup:
    ; ---- 2a. LEAD (Voice 0, bit 0) ----
    mov a, !ZP_MUTE_MASK
    and a, #$01
    bne .p2_l_unmuted
    jmp .p2_bass
.p2_l_unmuted:
    mov a, !ZP_STEP_IDX
    clrc : adc a, #18
    mov y, a
    mov a, (!ZP_BAR_PTR_L)+y
    cmp a, #64                     ; 64 = HOLD: restore target pitch if grace ran on prev 16th!
    bne .p2_l_chk_note
    mov a, !ZP_LEAD_ACT
    beq .p2_l_skip
    mov a, !ZP_LEAD_EXPR
    cmp a, #$02
    bne .p2_l_skip
    mov $f2, #$02 : mov $f3, !ZP_LEAD_TGT_L
    mov $f2, #$03 : mov $f3, !ZP_LEAD_TGT_H
.p2_l_skip:
    jmp .p2_bass
.p2_l_chk_note:
    cmp a, #66                     ; 66..91 -> MIDI 59..84 (tok - 7)
    bcs .p2_l_note
    jmp .p2_bass
.p2_l_note:
    setc : sbc a, #7               ; MIDI 59..84
    mov !ZP_LEAD_MIDI, a
    mov !ZP_NOTE_MIDI, a
    mov !ZP_VOICE_REG, #$00        ; Voice 0
    mov y, #$02                    ; STYLE_META+2 = lead_patch (0..7)
    mov a, (!ZP_META_PTR_L)+y
    mov !ZP_SRCN, a
    mov y, #$08                    ; STYLE_META+8 = lead_vol
    mov a, (!ZP_META_PTR_L)+y
    call ScaleDynVol
    mov !ZP_VOL_R, a               ; Lead slightly right: L=94%, R=100%
    mov !ZP_TMP0, a
    lsr a : lsr a : lsr a : lsr a
    mov !ZP_TMP1, a
    mov a, !ZP_TMP0 : setc : sbc a, !ZP_TMP1
    mov !ZP_VOL_L, a

    ; Save target pitch and handle SLIDE_SWELL portamento!
    call ComputeMelodicPitch
    mov !ZP_LEAD_TGT_L, !ZP_PITCH_L
    mov !ZP_LEAD_TGT_H, !ZP_PITCH_H

    mov !ZP_SLIDE_ACT, #$00
    mov a, !ZP_LEAD_EXPR
    cmp a, #$03                    ; SLIDE_SWELL?
    bne .l_no_slide
    ; Slide from previous pitch (if valid) or target - target>>3 (~-2 semitones)!
    mov a, !ZP_LEAD_PRV_L : or a, !ZP_LEAD_PRV_H
    beq .l_slide_sub2
    mov !ZP_PITCH_L, !ZP_LEAD_PRV_L
    mov !ZP_PITCH_H, !ZP_LEAD_PRV_H
    bra .l_slide_on
.l_slide_sub2:
    mov !ZP_TMP0, !ZP_LEAD_TGT_L
    mov !ZP_TMP1, !ZP_LEAD_TGT_H
    lsr !ZP_TMP1 : ror !ZP_TMP0
    lsr !ZP_TMP1 : ror !ZP_TMP0
    lsr !ZP_TMP1 : ror !ZP_TMP0
    setc
    mov a, !ZP_LEAD_TGT_L : sbc a, !ZP_TMP0 : mov !ZP_PITCH_L, a
    mov a, !ZP_LEAD_TGT_H : sbc a, !ZP_TMP1 : mov !ZP_PITCH_H, a
.l_slide_on:
    mov !ZP_SLIDE_ACT, #$01
    mov !ZP_SLIDE_DIV, #$00
.l_no_slide:
    mov !ZP_LEAD_CUR_L, !ZP_PITCH_L
    mov !ZP_LEAD_CUR_H, !ZP_PITCH_H
    mov !ZP_LEAD_PRV_L, !ZP_LEAD_TGT_L
    mov !ZP_LEAD_PRV_H, !ZP_LEAD_TGT_H
    mov !ZP_LEAD_ACT, #$01
    mov !ZP_LEAD_AGE, #$00
    mov !ZP_VIB_DIV, #$00
    mov !ZP_VIB_PHASE, #$00

    call ProgramVoiceCommon
    or !ZP_KON_MASK, #$01
    or !ZP_VOICE_TRIG, #$01

.p2_bass:
    ; ---- 2b. BASS (Voice 1, bit 1) ----
    mov a, !ZP_MUTE_MASK
    and a, #$02
    beq .p2_chords
    mov a, !ZP_STEP_IDX
    clrc : adc a, #10
    mov y, a
    mov a, (!ZP_BAR_PTR_L)+y
    cmp a, #50                     ; 50..63 -> MIDI 40..53 (tok - 10)
    bcc .p2_chords
    setc : sbc a, #10
    mov !ZP_NOTE_MIDI, a
    mov !ZP_VOICE_REG, #$10        ; Voice 1
    mov y, #$03                    ; STYLE_META+3 = bass_patch (0..7 -> SRCN 8..15)
    mov a, (!ZP_META_PTR_L)+y
    clrc : adc a, #8
    mov !ZP_SRCN, a
    mov y, #$09                    ; STYLE_META+9 = bass_vol
    mov a, (!ZP_META_PTR_L)+y
    call ScaleDynVol
    mov !ZP_VOL_L, a               ; Bass dead center
    mov !ZP_VOL_R, a
    call ProgramMelodicVoice
    or !ZP_KON_MASK, #$02
    or !ZP_VOICE_TRIG, #$02

.p2_chords:
    ; ---- 2c. CHORDS / ARP (Voices 2, 3, plus V4 when AI_VOICE_ROLE == 0) ----
    mov a, !ZP_MUTE_MASK
    and a, #$04
    bne .p2_ch_go1
    jmp .p2_choir
.p2_ch_go1:
    mov a, !ZP_ARP_CMD
    bne .p2_ch_go2
    jmp .p2_choir
.p2_ch_go2:
    cmp a, #$10                    ; HOLD
    bne .p2_ch_go3
    jmp .p2_choir
.p2_ch_go3:

    mov y, #$04                    ; STYLE_META+4 = chord_patch (0..7 -> SRCN 16..23)
    mov a, (!ZP_META_PTR_L)+y
    clrc : adc a, #16
    mov !ZP_SRCN, a
    mov y, #$0A                    ; STYLE_META+10 = chord_vol
    mov a, (!ZP_META_PTR_L)+y
    call ScaleDynVol
    mov !ZP_TMP2, a                ; chord base vol

    ; Preload CHORD_NOTES[chord_id][0..2] with optional +12 octave shift (bit 3 of ARP_CMD!)
    mov a, !ZP_CHORD_ID
    mov !ZP_TMP0, a
    asl a : clrc : adc a, !ZP_TMP0
    mov x, a
    mov a, !ZP_ARP_CMD
    and a, #$08
    beq .ch_no_oct
    mov a, #12
.ch_no_oct:
    mov !ZP_TMP3, a                ; 0 or 12
    mov a, !CHORD_NOTES+x   : clrc : adc a, !ZP_TMP3 : mov !ZP_CH_NOTE0, a
    mov a, !CHORD_NOTES+1+x : clrc : adc a, !ZP_TMP3 : mov !ZP_CH_NOTE1, a
    mov a, !CHORD_NOTES+2+x : clrc : adc a, !ZP_TMP3 : mov !ZP_CH_NOTE2, a

    ; If AI Choir is ACTIVE (AI_VOICE_ROLE != 0), pack chord onto V2 & V3 cleanly!
    mov a, !ZP_AI_ROLE
    beq .ch_3voice

    ; 2-voice smart chord voicing on V2 (left) & V3 (right) while V4 sings AI Choir!
    mov a, !ZP_ARP_CMD
    and a, #$07
    cmp a, #$06                    ; bits 1+2 (n1 + n2)
    beq .ch2_n1_n2
    ; If bit 0 set -> V2 plays n0
    mov a, !ZP_ARP_CMD
    and a, #$01
    beq .ch2_chk_v3
    mov !ZP_NOTE_MIDI, !ZP_CH_NOTE0
    call TriggerChordV2
.ch2_chk_v3:
    ; Prefer bit 2 (n2), else bit 1 (n1) on V3
    mov a, !ZP_ARP_CMD
    and a, #$04
    bne .ch2_v3_n2
    mov a, !ZP_ARP_CMD
    and a, #$02
    beq .p2_choir
    mov !ZP_NOTE_MIDI, !ZP_CH_NOTE1
    call TriggerChordV3
    bra .p2_choir
.ch2_v3_n2:
    mov !ZP_NOTE_MIDI, !ZP_CH_NOTE2
    call TriggerChordV3
    bra .p2_choir
.ch2_n1_n2:
    mov !ZP_NOTE_MIDI, !ZP_CH_NOTE1
    call TriggerChordV2
    mov !ZP_NOTE_MIDI, !ZP_CH_NOTE2
    call TriggerChordV3
    bra .p2_choir

.ch_3voice:
    ; Full 3-voice chord across V2 (n0 left), V3 (n2 right), V4 (n1 center) when Choir OFF!
    mov a, !ZP_ARP_CMD
    and a, #$01
    beq .ch3_v3
    mov !ZP_NOTE_MIDI, !ZP_CH_NOTE0
    call TriggerChordV2
.ch3_v3:
    mov a, !ZP_ARP_CMD
    and a, #$04
    beq .ch3_v4
    mov !ZP_NOTE_MIDI, !ZP_CH_NOTE2
    call TriggerChordV3
.ch3_v4:
    mov a, !ZP_ARP_CMD
    and a, #$02
    beq .p2_choir
    mov !ZP_NOTE_MIDI, !ZP_CH_NOTE1
    mov !ZP_VOICE_REG, #$40
    mov a, !ZP_TMP2
    mov !ZP_VOL_L, a : mov !ZP_VOL_R, a
    call ProgramMelodicVoice
    or !ZP_KON_MASK, #$10
    or !ZP_VOICE_TRIG, #$04

.p2_choir:
    ; ---- 2d. LIVE AI-SYNTHESIZED BRR VOCAL CHOIR (Voice 4, bit 4) ----
    mov a, !ZP_MUTE_MASK
    and a, #$10
    beq .p2_drums
    mov a, !ZP_AI_NOTE
    cmp a, #$FE                    ; $FE = OFF, $FF = HOLD
    bcs .p2_drums
    ; Trigger live SuperFX-forged 72-byte BRR patch (SRCN 30 or 31, F_native = 250 Hz!)
    mov !ZP_NOTE_MIDI, a
    mov !ZP_VOICE_REG, #$40
    mov !ZP_SRCN, !ZP_AI_SRCN

    ; Choir nominal volume = 72% of lead_vol scaled by DYN_VOL!
    mov y, #$08                    ; STYLE_META+8 = lead_vol
    mov a, (!ZP_META_PTR_L)+y
    call ScaleDynVol
    mov !ZP_TMP0, a
    lsr a : lsr a                  ; 25%
    mov !ZP_TMP1, a
    mov a, !ZP_TMP0 : setc : sbc a, !ZP_TMP1 ; 75% of lead vol (lush & never drowns lead!)
    mov !ZP_CHOIR_TGT, #$00
    mov y, !ZP_AI_ROLE
    cmp y, #$03                    ; CHOIR_SWELL? Start at 40% & crescendo up!
    bne .ch_no_sw
    mov !ZP_CHOIR_TGT, a
    lsr a                          ; start at 50% and swell up to target!
    mov !ZP_CHOIR_SW_V, a
    mov !ZP_CHOIR_DIV, #$00
.ch_no_sw:
    ; Pan Choir slightly LEFT (L=100%, R=87%) to balance Lead on RIGHT!
    mov !ZP_VOL_L, a
    mov !ZP_TMP0, a
    lsr a : lsr a : lsr a
    mov !ZP_TMP1, a
    mov a, !ZP_TMP0 : setc : sbc a, !ZP_TMP1
    mov !ZP_VOL_R, a

    ; Compute 128-sample AI BRR pitch = SDSP_PITCH[clamp(midi+trans, 52..79) - 40] << 1!
    mov a, !ZP_NOTE_MIDI
    clrc : adc a, !ZP_TRANS
    cmp a, #52 : bcs .ai_lo_ok : mov a, #52
.ai_lo_ok:
    cmp a, #80 : bcc .ai_hi_ok : mov a, #79
.ai_hi_ok:
    setc : sbc a, #40
    asl a
    mov x, a
    mov a, !SDSP_PITCH+x
    asl a
    mov !ZP_PITCH_L, a
    mov a, !SDSP_PITCH+1+x
    rol a
    mov !ZP_PITCH_H, a
    call ProgramVoiceCommon
    or !ZP_KON_MASK, #$10
    or !ZP_VOICE_TRIG, #$10

.p2_drums:
    ; ---- 2e. STUDIO PERCUSSION (Voices 5, 6, 7 -> bits 5, 6, 7) ----
    mov a, !ZP_MUTE_MASK
    and a, #$08
    bne .p2_dr_go1
    jmp .do_kon
.p2_dr_go1:
    mov a, !ZP_DRUM_MASK
    bne .p2_dr_go2
    jmp .do_kon
.p2_dr_go2:

    mov y, #$0B                    ; STYLE_META+11 = drum_vol
    mov a, (!ZP_META_PTR_L)+y
    call ScaleDynVol
    mov !ZP_TMP2, a                ; drum base vol

    ; Voice 5: KICK ($01 -> SRCN 24)
    mov a, !ZP_DRUM_MASK
    and a, #$01
    beq .p2_d_snare
    mov !ZP_VOICE_REG, #$50
    mov !ZP_SRCN, #24
    mov a, !ZP_TMP2
    mov !ZP_VOL_L, a : mov !ZP_VOL_R, a
    call ProgramDrumVoice
    or !ZP_KON_MASK, #$20
    or !ZP_VOICE_TRIG, #$08

.p2_d_snare:
    ; Voice 6: SNARE ($02 -> SRCN 25), TOM ($10 -> SRCN 28), or RIMSHOT ($20 -> SRCN 29)
    mov a, !ZP_DRUM_MASK
    and a, #$02
    beq .p2_d_tom_rim
    mov !ZP_VOICE_REG, #$60
    mov !ZP_SRCN, #25
    mov a, !ZP_TMP2
    mov !ZP_VOL_L, a
    lsr a : lsr a : lsr a
    mov !ZP_TMP0, a
    mov a, !ZP_TMP2 : setc : sbc a, !ZP_TMP0
    mov !ZP_VOL_R, a
    call ProgramDrumVoice
    or !ZP_KON_MASK, #$40
    or !ZP_VOICE_TRIG, #$08
    ; If BOTH Snare+Tom ($12), trigger Tom on Voice 5!
    mov a, !ZP_DRUM_MASK
    and a, #$10
    beq .p2_d_hat
    mov !ZP_VOICE_REG, #$50
    mov !ZP_SRCN, #28
    mov a, !ZP_TMP2
    mov !ZP_VOL_L, a : mov !ZP_VOL_R, a
    call ProgramDrumVoice
    or !ZP_KON_MASK, #$20
    bra .p2_d_hat

.p2_d_tom_rim:
    mov a, !ZP_DRUM_MASK
    and a, #$10
    beq .p2_d_rim
    mov !ZP_VOICE_REG, #$60
    mov !ZP_SRCN, #28
    mov a, !ZP_TMP2
    mov !ZP_VOL_L, a : mov !ZP_VOL_R, a
    call ProgramDrumVoice
    or !ZP_KON_MASK, #$40
    or !ZP_VOICE_TRIG, #$08
    bra .p2_d_hat

.p2_d_rim:
    mov a, !ZP_DRUM_MASK
    and a, #$20
    beq .p2_d_hat
    mov !ZP_VOICE_REG, #$60
    mov !ZP_SRCN, #29              ; Crisp wooden Rimshot/Shaker!
    mov a, !ZP_TMP2
    lsr a : clrc : adc a, !ZP_TMP2
    lsr a                          ; 75% tasteful intro/bridge accent
    mov !ZP_VOL_L, a : mov !ZP_VOL_R, a
    call ProgramDrumVoice
    or !ZP_KON_MASK, #$40
    or !ZP_VOICE_TRIG, #$08

.p2_d_hat:
    ; Voice 7: CRASH ($08 -> SRCN 27) or CH_HAT ($04 -> SRCN 26)
    mov a, !ZP_DRUM_MASK
    and a, #$08
    bne .p2_d_crash
    mov a, !ZP_DRUM_MASK
    and a, #$04
    beq .do_kon
    mov !ZP_SRCN, #26
    mov a, !ZP_TMP2
    lsr a : lsr a
    mov !ZP_TMP0, a
    mov a, !ZP_TMP2 : setc : sbc a, !ZP_TMP0 ; 75%
    mov !ZP_VOL_R, a
    lsr a : lsr a
    mov !ZP_TMP0, a
    mov a, !ZP_VOL_R : setc : sbc a, !ZP_TMP0
    mov !ZP_VOL_L, a
    bra .p2_d_v7_go
.p2_d_crash:
    mov !ZP_SRCN, #27
    mov a, !ZP_TMP2
    mov !ZP_VOL_R, a
    lsr a : lsr a
    mov !ZP_TMP0, a
    mov a, !ZP_TMP2 : setc : sbc a, !ZP_TMP0
    mov !ZP_VOL_L, a
.p2_d_v7_go:
    mov !ZP_VOICE_REG, #$70
    call ProgramDrumVoice
    or !ZP_KON_MASK, #$80
    or !ZP_VOICE_TRIG, #$08

.do_kon:
    mov a, !ZP_KON_MASK
    beq .play_done
    mov $f2, #$4C : mov $f3, a
.play_done:
    ret

; ============================================================================
; Helpers: Chord, AI Choir, Drum Decoding, Pitch, Volume & DSP Voice Setup
; ============================================================================
TriggerChordV2:
    mov !ZP_VOICE_REG, #$20
    mov a, !ZP_TMP2
    mov !ZP_VOL_L, a               ; Left pan: L=100%, R=75%
    lsr a : lsr a
    mov !ZP_TMP0, a
    mov a, !ZP_TMP2 : setc : sbc a, !ZP_TMP0
    mov !ZP_VOL_R, a
    call ProgramMelodicVoice
    or !ZP_KON_MASK, #$04
    or !ZP_VOICE_TRIG, #$04
    ret

TriggerChordV3:
    mov !ZP_VOICE_REG, #$30
    mov a, !ZP_TMP2
    mov !ZP_VOL_R, a               ; Right pan: L=75%, R=100%
    lsr a : lsr a
    mov !ZP_TMP0, a
    mov a, !ZP_TMP2 : setc : sbc a, !ZP_TMP0
    mov !ZP_VOL_L, a
    call ProgramMelodicVoice
    or !ZP_KON_MASK, #$08
    or !ZP_VOICE_TRIG, #$04
    ret

; ComputeAiChoirNote: Implements SPEC.md §3.6 exact deterministic AI_VOICE_ROLE!
; Output !ZP_AI_NOTE: $FE = OFF/release, $FF = HOLD, else MIDI 60..76
ComputeAiChoirNote:
    mov a, !ZP_AI_ROLE
    bne .ai_active
    mov !ZP_AI_NOTE, #$FE          ; 0 = OFF
    ret
.ai_active:
    cmp a, #$02
    beq .ai_counter
    cmp a, #$03
    beq .ai_swell

    ; Role 1: SUSTAINED_HARMONY
    ;   step 0 -> to_choir(c1[2]), step 4 -> to_choir(c2[2]) if c2 != c1 else HOLD
    mov a, !ZP_STEP_IDX
    beq .ai_r1_s0
    cmp a, #$04
    beq .ai_r1_s4
    mov !ZP_AI_NOTE, #$FF          ; HOLD
    ret
.ai_r1_s0:
    mov y, #$00 : mov a, (!ZP_BAR_PTR_L)+y : and a, #$0F
    call GetChordNote2
    bra .ai_to_choir
.ai_r1_s4:
    mov y, #$00 : mov a, (!ZP_BAR_PTR_L)+y : mov !ZP_TMP0, a
    mov y, #$01 : mov a, (!ZP_BAR_PTR_L)+y
    cmp a, !ZP_TMP0
    bne .ai_r1_s4_chg
    mov !ZP_AI_NOTE, #$FF
    ret
.ai_r1_s4_chg:
    and a, #$0F
    call GetChordNote2
    bra .ai_to_choir

.ai_counter:
    ; Role 2: SOARING_COUNTER (step 0: c1[1], step 2: c1[2], step 4: c2[0]+12, step 6: c2[1])
    mov a, !ZP_STEP_IDX
    beq .ai_r2_s0
    cmp a, #$02 : beq .ai_r2_s2
    cmp a, #$04 : beq .ai_r2_s4
    cmp a, #$06 : beq .ai_r2_s6
    mov !ZP_AI_NOTE, #$FF
    ret
.ai_r2_s0:
    mov y, #$00 : mov a, (!ZP_BAR_PTR_L)+y : and a, #$0F
    call GetChordNote1
    bra .ai_to_choir
.ai_r2_s2:
    mov y, #$00 : mov a, (!ZP_BAR_PTR_L)+y : and a, #$0F
    call GetChordNote2
    bra .ai_to_choir
.ai_r2_s4:
    mov y, #$01 : mov a, (!ZP_BAR_PTR_L)+y : and a, #$0F
    call GetChordNote0
    clrc : adc a, #12
    bra .ai_to_choir
.ai_r2_s6:
    mov y, #$01 : mov a, (!ZP_BAR_PTR_L)+y : and a, #$0F
    call GetChordNote1
    bra .ai_to_choir

.ai_swell:
    ; Role 3: CHOIR_SWELL (step 0: c1[2], step 4: c2[1])
    mov a, !ZP_STEP_IDX
    beq .ai_r1_s0
    cmp a, #$04 : beq .ai_r2_s6
    mov !ZP_AI_NOTE, #$FF
    ret

.ai_to_choir:
    ; to_choir(m) = m + 12 if m < 60 else (m - 12 if m > 79 else m)
    cmp a, #60
    bcs .tc_hi
    clrc : adc a, #12
    bra .tc_done
.tc_hi:
    cmp a, #80
    bcc .tc_done
    setc : sbc a, #12
.tc_done:
    mov !ZP_AI_NOTE, a
    ret

GetChordNote0:
    mov !ZP_TMP0, a : asl a : clrc : adc a, !ZP_TMP0 : mov x, a
    mov a, !CHORD_NOTES+x
    ret
GetChordNote1:
    mov !ZP_TMP0, a : asl a : clrc : adc a, !ZP_TMP0 : mov x, a
    mov a, !CHORD_NOTES+1+x
    ret
GetChordNote2:
    mov !ZP_TMP0, a : asl a : clrc : adc a, !ZP_TMP0 : mov x, a
    mov a, !CHORD_NOTES+2+x
    ret

ComputeChordCmd:
    mov a, !ZP_STEP_IDX
    cmp a, #$04
    bcs .cc_h2
    mov y, #$00 : mov a, (!ZP_BAR_PTR_L)+y
    bra .cc_got_ch
.cc_h2:
    mov y, #$01 : mov a, (!ZP_BAR_PTR_L)+y
.cc_got_ch:
    and a, #$0F
    mov !ZP_CHORD_ID, a

    mov y, #$02
    mov a, (!ZP_BAR_PTR_L)+y
    setc : sbc a, #16
    and a, #$07
    asl a : asl a : asl a
    clrc : adc a, !ZP_STEP_IDX
    mov x, a
    mov a, !ARP_PATTERNS+x
    mov !ZP_ARP_CMD, a

    cmp a, #$10
    bne .cc_ret
    mov a, !ZP_STEP_IDX
    cmp a, #$04
    bne .cc_ret
    mov y, #$00 : mov a, (!ZP_BAR_PTR_L)+y : mov !ZP_TMP0, a
    mov y, #$01 : mov a, (!ZP_BAR_PTR_L)+y
    cmp a, !ZP_TMP0
    beq .cc_ret
    mov !ZP_ARP_CMD, #$07
.cc_ret:
    ret

ComputeDrumMask:
    mov a, !ZP_STEP_IDX
    lsr a                          ; beat = step >> 1 (0..3)
    clrc : adc a, #$06             ; SMUS v2: bar[6 + beat] (40..47)
    mov y, a
    mov a, (!ZP_BAR_PTR_L)+y
    setc : sbc a, #40
    and a, #$07
    asl a
    mov !ZP_TMP0, a
    mov a, !ZP_STEP_IDX
    and a, #$01
    clrc : adc a, !ZP_TMP0
    mov x, a
    mov a, !DRUM_BEATS+x
    mov !ZP_DRUM_MASK, a
    ret

; ScaleDynVol: A = base_vol (0..127) -> returns A = (A * !ZP_DYN_SCALE) >> 7
ScaleDynVol:
    mov y, !ZP_DYN_SCALE
    mul ya
    asl a
    mov a, y
    rol a
    ret

ComputeMelodicPitch:
    mov a, !ZP_NOTE_MIDI
    clrc : adc a, !ZP_TRANS
    cmp a, #40 : bcs .pm_lo_ok : mov a, #40
.pm_lo_ok:
    cmp a, #88 : bcc .pm_hi_ok : mov a, #87
.pm_hi_ok:
    setc : sbc a, #40
    asl a
    mov x, a
    mov a, !SDSP_PITCH+x     : mov !ZP_PITCH_L, a
    mov a, !SDSP_PITCH+1+x   : mov !ZP_PITCH_H, a
    ret

ProgramMelodicVoice:
    call ComputeMelodicPitch
    bra ProgramVoiceCommon

ProgramDrumVoice:
    mov !ZP_PITCH_L, #$00
    mov !ZP_PITCH_H, #$10

ProgramVoiceCommon:
    mov y, !ZP_VOICE_REG
    mov $f2, y : mov $f3, !ZP_VOL_L      ; VxVOLL
    inc y
    mov $f2, y : mov $f3, !ZP_VOL_R      ; VxVOLR
    inc y
    mov $f2, y : mov $f3, !ZP_PITCH_L    ; VxPITCHL
    inc y
    mov $f2, y : mov $f3, !ZP_PITCH_H    ; VxPITCHH
    inc y
    mov $f2, y : mov $f3, !ZP_SRCN       ; VxSRCN
    inc y
    mov a, !ZP_SRCN
    asl a
    mov x, a
    mov a, !ADSR_TBL+x
    mov $f2, y : mov $f3, a              ; VxADSR1
    inc y
    mov a, !ADSR_TBL+1+x
    mov $f2, y : mov $f3, a              ; VxADSR2
    inc y
    mov $f2, y : mov $f3, #$00           ; VxGAIN
    ret

WaitDspTwoSamples:
    mov y, #16
.wd_lp:
    dbnz y, .wd_lp
    ret
