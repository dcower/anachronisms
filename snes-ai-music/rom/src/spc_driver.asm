; ============================================================================
; Sony SPC700 + S-DSP Autonomous 8-Voice Polyphonic Sound Driver (SMUS v1)
; ============================================================================
; Assembled natively via: asar (norom, arch spc700, base $0200)
; Uploaded to ARAM $0200 by 65C816 via Sony IPL Boot ROM ($2140-$2143).
;
; ARAM Memory Map:
;   $0000..$00EF : Zero Page driver state & scratch
;   $00F0..$00FF : SPC700 Hardware I/O ($F1 CTRL, $F2/$F3 DSP, $F4-$F7 IPC, $FA/$FD T0)
;   $0100..$01FF : SPC700 Stack
;   $0200..$0BFF : Driver executable code (~1.3 KB)
;   $0C00..$0C1F : Bar Buffer A (32 B: tokens[24], style, trans, mute, echo, flags, pad[3])
;   $0C20..$0C3F : Bar Buffer B (32 B)
;   $0D00..$0D2F : CHORD_NOTES[16][3] (48 B)
;   $0D30..$0D6F : ARP_PATTERNS[8][8] (64 B)
;   $0D70..$0D7F : DRUM_BEATS[8][2]   (16 B)
;   $0D80..$0DFF : STYLE_META[8][16]  (128 B)
;   $0E00..$0E5F : SDSP_PITCH[48]     (96 B, uint16 LE, MIDI 40..87)
;   $0E60..$0E63 : DYN_VOL[4]         (4 B)
;   $0E80..$0EBF : ADSR_TBL[32][2]    (64 B: ADSR1, ADSR2 per SRCN)
;   $1000..$107F : S-DSP BRR Sample Directory (DIR=$10, 32 x 4 B)
;   $2000..$3FFF : 29 BRR Instruments (8 Lead, 8 Bass, 8 Chord, 5 Drums)
;   $D000..$FFFF : S-DSP Hardware Stereo 8-Tap FIR Echo Ring Buffer (ESA=$D0, 12 KB)
; ============================================================================

asar 1.90
norom
arch spc700

; ---- Zero Page State ($00..$4F) ----
!ZP_ACK_SEQ    = $00    ; last acknowledged 65C816 command sequence on $F4
!ZP_PLAYING    = $01    ; 0=stopped, 1=playing
!ZP_PAUSED     = $02    ; 0=running, 1=paused
!ZP_ACT_BUF    = $03    ; 0=Buf A ($0C00), 1=Buf B ($0C20)
!ZP_BUF_FULL_A = $04    ; 1 if Buf A holds valid bar
!ZP_BUF_FULL_B = $05    ; 1 if Buf B holds valid bar
!ZP_CUR_STEP   = $06    ; next eighth-note step to play (0..8)
!ZP_DISP_STEP  = $07    ; last played eighth-note step (0..7) for HUD
!ZP_TICK_ACC   = $08    ; accumulated 250 Hz Timer 0 ticks
!ZP_STEP_TICKS = $09    ; Timer 0 ticks per eighth note (STYLE_META+1)
!ZP_BAR_CNT    = $0A    ; total bars started (wrapping uint8)
!ZP_UNDERRUN   = $0B    ; latched 1 if bar boundary hit with next buf empty
!ZP_STEP_SEQ   = $0C    ; 4-bit counter incremented on every step trigger
!ZP_VOICE_TRIG = $0D    ; bit0=Lead, bit1=Bass, bit2=Chord, bit3=Drum on last step

!ZP_STYLE      = $10    ; active style_id (0..7)
!ZP_TRANS      = $11    ; signed int8 key transpose (-5..+5)
!ZP_MUTE_MASK  = $12    ; bit0=Lead, bit1=Bass, bit2=Chord, bit3=Drum (1=ON)
!ZP_ECHO_MODE  = $13    ; 0=STYLE, 1=CATH, 2=OFF
!ZP_LAST_STYLE = $14    ; last applied echo/tempo style ($FF = force update)
!ZP_LAST_ECHO  = $15    ; last applied echo_mode ($FF = force update)

; Current bar pointer & step scratch ($20..$3F)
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

; ARAM Table Constants
!BAR_BUF_A     = $0C00
!BAR_BUF_B     = $0C20
!CHORD_NOTES   = $0D00
!ARP_PATTERNS  = $0D30
!DRUM_BEATS    = $0D70
!STYLE_META    = $0D80
!SDSP_PITCH    = $0E00
!DYN_VOL       = $0E60
!ADSR_TBL      = $0E80

org $0000
base $0200

SpcEntry:
    clrp
    mov x, #$EF
    mov sp, x

    ; Clear Zero Page $00..$4F
    mov a, #$00
    mov x, #$00
.clr_zp:
    mov $00+x, a
    inc x
    cmp x, #$50
    bne .clr_zp

    mov !ZP_MUTE_MASK, #$0F      ; all 4 tracks unmuted by default
    mov !ZP_LAST_STYLE, #$FF
    mov !ZP_LAST_ECHO, #$FF
    mov !ZP_STEP_TICKS, #60      ; default 124 BPM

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

    ; Master Volume & 8-tap warm low-pass SNES FIR filter (sum = 127)
    mov $f2, #$0C : mov $f3, #$56  ; MVOLL (clean punchy mix, zero clipping!)
    mov $f2, #$1C : mov $f3, #$56  ; MVOLR
    mov $f2, #$0F : mov $f3, #12   ; C0
    mov $f2, #$1F : mov $f3, #24   ; C1
    mov $f2, #$2F : mov $f3, #32   ; C2
    mov $f2, #$3F : mov $f3, #28   ; C3
    mov $f2, #$4F : mov $f3, #18   ; C4
    mov $f2, #$5F : mov $f3, #8    ; C5
    mov $f2, #$6F : mov $f3, #4    ; C6
    mov $f2, #$7F : mov $f3, #1    ; C7

    ; Clear KOFF, enable output + echo writes
    call ApplyEchoSettings
    mov $f2, #$5C : mov $f3, #$00
    mov $f2, #$6C : mov $f3, #$00  ; FLG: unmute, echo write enabled!

    ; Start Timer 0 at 250 Hz (8000 Hz / 32 = 250 Hz = 4.0 ms/tick)
    mov $f1, #$00
    mov $fa, #32
    mov $f1, #$01                  ; Enable Timer 0, IPL ROM off
    mov a, $fd                     ; Clear initial T0OUT

    ; Publish initial status & ack_seq = 0 to 65C816
    call PublishStatus
    mov $f4, #$00

; ============================================================================
; MAIN AUTONOMOUS SPC700 LOOP (IPC Poll + 250 Hz Timer 0 Sequencer)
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

    ; Accumulate ticks and check eighth-note step threshold
    clrc
    adc a, !ZP_TICK_ACC
    mov !ZP_TICK_ACC, a
.tick_chk:
    mov a, !ZP_TICK_ACC
    cmp a, !ZP_STEP_TICKS
    bcc MainLoop
    setc
    sbc a, !ZP_STEP_TICKS
    mov !ZP_TICK_ACC, a

    call AdvanceSequencer
    call PublishStatus
    bra .tick_chk

; ============================================================================
; PublishStatus: Write live status telemetry to $F5, $F6, $F7 (non-blocking)
;   $F5: bit0..2=disp_step, bit3=act_buf, bit4=fullA, bit5=fullB, bit6=play, bit7=underrun
;   $F6: bar_cnt
;   $F7: (step_seq << 4) | voice_trig_mask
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
    asl a : asl a : asl a : asl a
    or a, !ZP_VOICE_TRIG
    mov $f7, a
    ret

; ============================================================================
; HandleIpcCmd: Execute command in $F5 (args in $F6, $F7), echo seq on $F4
;   Cmd $01 = SET_CTRL: $F6 = mute[0..3] | (echo<<4)[4..5] | (pause<<6), $F7 = transpose
;   Cmd $02 = UPLOAD_BUF_A (followed by 16 x 2-byte transfers = 32 B -> $0C00)
;   Cmd $03 = UPLOAD_BUF_B (followed by 16 x 2-byte transfers = 32 B -> $0C20)
;   Cmd $04 = RESET_STREAM (stop playback, clear both buffers & underrun flag)
; ============================================================================
HandleIpcCmd:
    mov !ZP_IPC_CMD, $f5
    mov !ZP_IPC_A1, $f6
    mov !ZP_IPC_A2, $f7

    mov a, !ZP_IPC_CMD
    cmp a, #$01
    beq .cmd_ctrl
    cmp a, #$02
    beq .go_up_a
    cmp a, #$03
    beq .go_up_b
    cmp a, #$04
    beq .go_reset
    jmp .cmd_ack_done
.go_up_a:
    jmp .cmd_up_a
.go_up_b:
    jmp .cmd_up_b
.go_reset:
    jmp .cmd_reset

.cmd_ctrl:
    mov a, !ZP_IPC_A1
    and a, #$0F
    mov !ZP_MUTE_MASK, a
    mov a, !ZP_IPC_A1
    lsr a : lsr a : lsr a : lsr a
    and a, #$03
    mov !ZP_ECHO_MODE, a
    mov a, !ZP_IPC_A1
    and a, #$40
    beq .ctrl_unpause
    ; Pausing: key-off all voices cleanly!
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
    bra .cmd_ack_done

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
    mov $f2, #$5C : mov $f3, #$FF
    call WaitDspTwoSamples
    mov $f2, #$5C : mov $f3, #$00
    bra .cmd_ack_done

.cmd_up_a:
    mov !ZP_TMP_PTR_L, #$00
    mov !ZP_TMP_PTR_H, #$0C
    call ReceiveBar32
    mov !ZP_BUF_FULL_A, #$01
    ; If stopped, start playback immediately on Buf A!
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
    mov !ZP_TMP_PTR_H, #$0C
    call ReceiveBar32
    mov !ZP_BUF_FULL_B, #$01
    bra .up_done

.cmd_ack_done:
    call PublishStatus
    mov a, !ZP_IPC_SEQ
    mov !ZP_ACK_SEQ, a
    mov $f4, a
    ret

.up_done:
    ; PublishStatus BEFORE final ack so 65C816 sees updated buf_full immediately!
    call PublishStatus
    mov a, !ZP_ACK_SEQ
    mov $f4, a
    ret

; ReceiveBar32: Ack header seq, then receive 16 x 2 bytes ($F6,$F7) into (!ZP_TMP_PTR)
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
    ; Caller publishes status and writes final $F4 ack!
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
    ; Wait gracefully without crashing until next bar arrives
    ret

; ============================================================================
; LoadActiveBarHeader: Set !ZP_BAR_PTR, style, tempo, echo, dynamics
; ============================================================================
LoadActiveBarHeader:
    mov a, !ZP_ACT_BUF
    bne .hdr_b
    mov !ZP_BAR_PTR_L, #$00
    bra .hdr_ptr
.hdr_b:
    mov !ZP_BAR_PTR_L, #$20
.hdr_ptr:
    mov !ZP_BAR_PTR_H, #$0C

    ; Read style_id (byte 24)
    mov y, #24
    mov a, (!ZP_BAR_PTR_L)+y
    and a, #$07
    mov !ZP_STYLE, a

    ; Compute !ZP_META_PTR = $0D80 + style * 16
    asl a : asl a : asl a : asl a
    clrc : adc a, #$80
    mov !ZP_META_PTR_L, a
    mov !ZP_META_PTR_H, #$0D

    ; Update tempo ticks_250hz (STYLE_META + 1)
    mov y, #$01
    mov a, (!ZP_META_PTR_L)+y
    mov !ZP_STEP_TICKS, a

    ; Update DYN_VOL scale from bar[3] - 24
    mov y, #$03
    mov a, (!ZP_BAR_PTR_L)+y
    setc : sbc a, #24
    and a, #$03
    mov x, a
    mov a, !DYN_VOL+x
    mov !ZP_DYN_SCALE, a

    ; Apply echo settings if style or echo_mode changed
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
    cmp a, #$02
    beq .echo_off
    cmp a, #$01
    beq .echo_cath

    ; Mode 0: STYLE default from STYLE_META[style]
    mov a, !ZP_STYLE
    asl a : asl a : asl a : asl a
    clrc : adc a, #$80
    mov !ZP_TMP_PTR_L, a
    mov !ZP_TMP_PTR_H, #$0D
    mov y, #$05
    mov a, (!ZP_TMP_PTR_L)+y       ; echo_fb
    mov $f2, #$0D : mov $f3, a
    mov y, #$06
    mov a, (!ZP_TMP_PTR_L)+y       ; echo_delay (2..5)
    mov $f2, #$7D : mov $f3, a
    mov y, #$07
    mov a, (!ZP_TMP_PTR_L)+y       ; echo_vol
    mov $f2, #$2C : mov $f3, a     ; EVOLL
    setc : sbc a, #$03
    bcs .evr_ok
    mov a, #$00
.evr_ok:
    mov $f2, #$3C : mov $f3, a     ; EVOLR
    mov $f2, #$4D : mov $f3, #$DD  ; EON: Lead(0), Chords(2,3,4), Snare/Hat(6,7)
    ret

.echo_cath:
    mov $f2, #$0D : mov $f3, #80   ; lush cathedral EFB
    mov $f2, #$7D : mov $f3, #$06  ; EDL = 6 (96 ms, 12 KB)
    mov $f2, #$2C : mov $f3, #56   ; EVOLL
    mov $f2, #$3C : mov $f3, #52   ; EVOLR
    mov $f2, #$4D : mov $f3, #$DD
    ret

.echo_off:
    mov $f2, #$0D : mov $f3, #$00
    mov $f2, #$2C : mov $f3, #$00
    mov $f2, #$3C : mov $f3, #$00
    mov $f2, #$4D : mov $f3, #$00
    ret

; ============================================================================
; PlayCurrentStep: Decode all 4 tracks for !ZP_CUR_STEP (0..7) -> S-DSP V0..V7
; ============================================================================
PlayCurrentStep:
    mov a, !ZP_CUR_STEP
    mov !ZP_STEP_IDX, a
    mov !ZP_DISP_STEP, a
    inc !ZP_STEP_SEQ
    mov !ZP_VOICE_TRIG, #$00
    mov !ZP_KOFF_MASK, #$00
    mov !ZP_KON_MASK, #$00

    ; Ensure pointers are synced
    mov a, !ZP_ACT_BUF
    bne .ps_b
    mov !ZP_BAR_PTR_L, #$00
    bra .ps_p
.ps_b:
    mov !ZP_BAR_PTR_L, #$20
.ps_p:
    mov !ZP_BAR_PTR_H, #$0C

    mov a, !ZP_STYLE
    asl a : asl a : asl a : asl a
    clrc : adc a, #$80
    mov !ZP_META_PTR_L, a
    mov !ZP_META_PTR_H, #$0D

    ; ---- PASS 1: Determine KOFF mask for all 8 voices ----
    ; 1a. Lead (Voice 0): bar[16 + step]
    mov a, !ZP_STEP_IDX
    clrc : adc a, #16
    mov y, a
    mov a, (!ZP_BAR_PTR_L)+y
    cmp a, #52                     ; 52 = HOLD
    beq .p1_bass
    ; REST (53) or new NOTE (54..79) -> KOFF Voice 0
    or !ZP_KOFF_MASK, #$01

.p1_bass:
    ; 1b. Bass (Voice 1): bar[8 + step]
    mov a, !ZP_STEP_IDX
    clrc : adc a, #8
    mov y, a
    mov a, (!ZP_BAR_PTR_L)+y
    cmp a, #36                     ; 36 = HOLD
    beq .p1_chord
    or !ZP_KOFF_MASK, #$02

.p1_chord:
    ; 1c. Chords (Voices 2,3,4): ARP_PATTERNS[bar[2]-16][step]
    call ComputeChordCmd
    mov a, !ZP_ARP_CMD
    cmp a, #$10                    ; HOLD
    beq .p1_drums
    cmp a, #$00                    ; REST -> KOFF all 3 chord voices
    bne .p1_ch_trig
    or !ZP_KOFF_MASK, #$1C
    bra .p1_drums
.p1_ch_trig:
    ; Non-hold trigger step: KOFF all 3 chord voices (untriggered ring off, triggered re-attack cleanly)
    or !ZP_KOFF_MASK, #$1C

.p1_drums:
    ; 1d. Drums (Voices 5,6,7): DRUM_BEATS[bar[4+(step>>1)]-28][step&1]
    call ComputeDrumMask
    mov a, !ZP_DRUM_MASK
    beq .do_koff_pulse
    and a, #$01
    beq .p1_d2
    or !ZP_KOFF_MASK, #$20         ; V5 Kick
.p1_d2:
    mov a, !ZP_DRUM_MASK
    and a, #$12                    ; Snare ($02) or Tom ($10)
    beq .p1_d3
    or !ZP_KOFF_MASK, #$40         ; V6 Snare/Tom
    mov a, !ZP_DRUM_MASK
    and a, #$12
    cmp a, #$12                    ; Both Snare+Tom -> also steal V5 if no kick!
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
    beq .p2_bass
    mov a, !ZP_STEP_IDX
    clrc : adc a, #16
    mov y, a
    mov a, (!ZP_BAR_PTR_L)+y
    cmp a, #54                     ; 54..79 -> MIDI 59..84
    bcc .p2_bass
    clrc : adc a, #5               ; 54 + 5 = 59 (B3)
    mov !ZP_NOTE_MIDI, a
    mov !ZP_VOICE_REG, #$00        ; Voice 0
    mov y, #$02                    ; STYLE_META+2 = lead_patch (0..7)
    mov a, (!ZP_META_PTR_L)+y
    mov !ZP_SRCN, a
    mov y, #$08                    ; STYLE_META+8 = lead_vol
    mov a, (!ZP_META_PTR_L)+y
    call ScaleDynVol               ; A = scaled vol
    mov !ZP_VOL_R, a               ; Lead slightly right: L=94%, R=100%
    mov !ZP_TMP0, a
    lsr a : lsr a : lsr a : lsr a
    mov !ZP_TMP1, a
    mov a, !ZP_TMP0 : setc : sbc a, !ZP_TMP1
    mov !ZP_VOL_L, a
    call ProgramMelodicVoice
    or !ZP_KON_MASK, #$01
    or !ZP_VOICE_TRIG, #$01

.p2_bass:
    ; ---- 2b. BASS (Voice 1, bit 1) ----
    mov a, !ZP_MUTE_MASK
    and a, #$02
    beq .p2_chords
    mov a, !ZP_STEP_IDX
    clrc : adc a, #8
    mov y, a
    mov a, (!ZP_BAR_PTR_L)+y
    cmp a, #38                     ; 38..51 -> MIDI 40..53
    bcc .p2_chords
    clrc : adc a, #2               ; 38 + 2 = 40 (E2)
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
    ; ---- 2c. CHORDS / ARP (Voices 2, 3, 4 -> bits 2, 3, 4) ----
    mov a, !ZP_MUTE_MASK
    and a, #$04
    bne .p2_ch_go1
    jmp .p2_drums
.p2_ch_go1:
    mov a, !ZP_ARP_CMD
    bne .p2_ch_go2
    jmp .p2_drums
.p2_ch_go2:
    cmp a, #$10                    ; HOLD
    bne .p2_ch_go3
    jmp .p2_drums
.p2_ch_go3:

    ; Common SRCN & base vol for chord voices
    mov y, #$04                    ; STYLE_META+4 = chord_patch (0..7 -> SRCN 16..23)
    mov a, (!ZP_META_PTR_L)+y
    clrc : adc a, #16
    mov !ZP_SRCN, a
    mov y, #$0A                    ; STYLE_META+10 = chord_vol
    mov a, (!ZP_META_PTR_L)+y
    call ScaleDynVol
    mov !ZP_TMP2, a                ; chord base vol

    ; Compute CHORD_NOTES[chord_id] pointer = $0D00 + chord_id * 3
    mov a, !ZP_CHORD_ID
    mov !ZP_TMP0, a
    asl a
    clrc : adc a, !ZP_TMP0
    mov !ZP_TMP3, a                ; offset into CHORD_NOTES

    ; Voice 2: Root (bit 0 of arp_cmd; +12 if bit 3 set!), panned LEFT (L=100%, R=68%)
    mov a, !ZP_ARP_CMD
    and a, #$01
    beq .p2_ch_v3
    mov x, !ZP_TMP3
    mov a, !CHORD_NOTES+x
    bbc !ZP_ARP_CMD.3, .ch_v2_no8
    clrc : adc a, #12
.ch_v2_no8:
    mov !ZP_NOTE_MIDI, a
    mov !ZP_VOICE_REG, #$20
    mov a, !ZP_TMP2
    mov !ZP_VOL_L, a
    lsr a : lsr a
    mov !ZP_TMP0, a
    mov a, !ZP_TMP2 : setc : sbc a, !ZP_TMP0
    mov !ZP_VOL_R, a
    call ProgramMelodicVoice
    or !ZP_KON_MASK, #$04
    or !ZP_VOICE_TRIG, #$04

.p2_ch_v3:
    ; Voice 3: 3rd (bit 1 of arp_cmd), centered (L=88%, R=88%)
    mov a, !ZP_ARP_CMD
    and a, #$02
    beq .p2_ch_v4
    mov x, !ZP_TMP3
    inc x
    mov a, !CHORD_NOTES+x
    mov !ZP_NOTE_MIDI, a
    mov !ZP_VOICE_REG, #$30
    mov a, !ZP_TMP2
    mov !ZP_VOL_L, a
    mov !ZP_VOL_R, a
    call ProgramMelodicVoice
    or !ZP_KON_MASK, #$08
    or !ZP_VOICE_TRIG, #$04

.p2_ch_v4:
    ; Voice 4: 5th (bit 2 of arp_cmd), panned RIGHT (L=68%, R=100%)
    mov a, !ZP_ARP_CMD
    and a, #$04
    beq .p2_drums
    mov x, !ZP_TMP3
    inc x : inc x
    mov a, !CHORD_NOTES+x
    mov !ZP_NOTE_MIDI, a
    mov !ZP_VOICE_REG, #$40
    mov a, !ZP_TMP2
    mov !ZP_VOL_R, a
    lsr a : lsr a
    mov !ZP_TMP0, a
    mov a, !ZP_TMP2 : setc : sbc a, !ZP_TMP0
    mov !ZP_VOL_L, a
    call ProgramMelodicVoice
    or !ZP_KON_MASK, #$10
    or !ZP_VOICE_TRIG, #$04

.p2_drums:
    ; ---- 2d. PERCUSSION (Voices 5, 6, 7 -> bits 5, 6, 7) ----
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

    ; Voice 5: KICK (bit 0 = $01 -> SRCN 24)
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
    ; Voice 6: SNARE ($02 -> SRCN 25) or TOM ($10 -> SRCN 28)
    mov a, !ZP_DRUM_MASK
    and a, #$02
    beq .p2_d_tom_only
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
    ; If BOTH Snare+Tom ($12), also trigger Tom on Voice 5 (no kick in $12!)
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

.p2_d_tom_only:
    mov a, !ZP_DRUM_MASK
    and a, #$10
    beq .p2_d_hat
    mov !ZP_VOICE_REG, #$60
    mov !ZP_SRCN, #28
    mov a, !ZP_TMP2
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
    ; Hat slightly quieter (75%) & panned slightly right
    mov a, !ZP_TMP2
    lsr a : lsr a
    mov !ZP_TMP0, a
    mov a, !ZP_TMP2 : setc : sbc a, !ZP_TMP0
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
; Helpers: Chord/Drum Decoding, Volume Scaling, Voice Programming, DSP Wait
; ============================================================================
ComputeChordCmd:
    ; Choose bar[0] (steps 0..3) or bar[1] (steps 4..7)
    mov a, !ZP_STEP_IDX
    cmp a, #$04
    bcs .cc_h2
    mov y, #$00
    mov a, (!ZP_BAR_PTR_L)+y
    bra .cc_got_ch
.cc_h2:
    mov y, #$01
    mov a, (!ZP_BAR_PTR_L)+y
.cc_got_ch:
    and a, #$0F
    mov !ZP_CHORD_ID, a

    ; arp_mode = bar[2] - 16
    mov y, #$02
    mov a, (!ZP_BAR_PTR_L)+y
    setc : sbc a, #16
    and a, #$07
    asl a : asl a : asl a          ; arp_mode * 8
    clrc : adc a, !ZP_STEP_IDX
    mov x, a
    mov a, !ARP_PATTERNS+x
    mov !ZP_ARP_CMD, a

    ; SPEC.md §3.4: if cmd == $10 (HOLD) and step == 4 and bar[1] != bar[0] -> retrigger $07!
    cmp a, #$10
    bne .cc_ret
    mov a, !ZP_STEP_IDX
    cmp a, #$04
    bne .cc_ret
    mov y, #$00
    mov a, (!ZP_BAR_PTR_L)+y
    mov !ZP_TMP0, a
    mov y, #$01
    mov a, (!ZP_BAR_PTR_L)+y
    cmp a, !ZP_TMP0
    beq .cc_ret
    mov !ZP_ARP_CMD, #$07
.cc_ret:
    ret

ComputeDrumMask:
    mov a, !ZP_STEP_IDX
    lsr a                          ; beat = step >> 1 (0..3)
    clrc : adc a, #$04             ; bar[4 + beat]
    mov y, a
    mov a, (!ZP_BAR_PTR_L)+y
    setc : sbc a, #28
    and a, #$07
    asl a                          ; d * 2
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
    mul ya                         ; YA = A * dyn_scale
    asl a
    mov a, y
    rol a                          ; A = (Y*A) >> 7
    ret

; ProgramMelodicVoice: Applies !ZP_TRANS, clamps MIDI [40..87], writes VOL/PITCH/SRCN/ADSR
ProgramMelodicVoice:
    mov a, !ZP_NOTE_MIDI
    clrc : adc a, !ZP_TRANS
    cmp a, #40
    bcs .pm_lo_ok
    mov a, #40
.pm_lo_ok:
    cmp a, #88
    bcc .pm_hi_ok
    mov a, #87
.pm_hi_ok:
    setc : sbc a, #40              ; index 0..47
    asl a                          ; * 2
    mov x, a
    mov a, !SDSP_PITCH+x
    mov !ZP_PITCH_L, a
    mov a, !SDSP_PITCH+1+x
    mov !ZP_PITCH_H, a
    bra ProgramVoiceCommon

; ProgramDrumVoice: Pitch = $1000 (native 32 kHz)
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

; WaitDspTwoSamples: ~80 SPC700 cycles (> 2 S-DSP 32 kHz samples) between KOFF and KON
WaitDspTwoSamples:
    mov y, #16
.wd_lp:
    dbnz y, .wd_lp
    ret
