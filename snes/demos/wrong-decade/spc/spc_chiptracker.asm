; ============================================================================
; WRONG DECADE — Sony SPC700 + S-DSP 8-Voice Chiptracker Driver (<= 3.5 KB)
; ============================================================================
; Assembled via: asar (norom, arch spc700, base $0200) -> out/spc_driver.bin
; Fits strictly in $0200..$0FFF (<= 3,584 B) before Live Pattern Buffer $1000!
; ============================================================================

asar 1.90
norom
arch spc700

; ---- ARAM Fixed Addresses ----
!UNIT_VALID_L   = $1030
!UNIT_VALID_H   = $1031
!BAR_ORDER      = $1620   ; v9: 45 bars x 8 B = 360 B (120 triplets exact @ $1620..$1787!)

; Static Tables ($1900..$1BFF)
!SDSP_PITCH     = $1900   ; 72 x uint16 LE (P_64 for MIDI 24..95; N=32 = midi-12)
!ADSR_TBL       = $1990   ; 18 x 2 B
!VIB_LUT        = $19B4   ; 16 B signed int8 sine (-24..+24)
!PWM_SEQ        = $19C4   ; 16 B SRCN sequence (1..7)
!TICK_LEN       = $19D4   ; 6 B [7,7,6,7,7,6]
!FIR_SWEEP      = $19E0   ; 18 x 8 B (0=LOWPASS, 1..15=sweep, 16=FLAT)
!ECHO_PRESETS   = $1A70   ; 4 x 4 B (0=NORM, 1=DEEP, 2=TAIL, 3=LSD_SWIRL)
!UNIT_ADDR_TBL  = $1A80   ; 16 x uint16 LE pattern unit ARAM addresses
!BASS_INST_TBL  = $1AA0   ; 4 B [SLAP, SAW, TRI, SINE]
!LEAD_VAL_MASK  = $1AA4   ; 6 B UNIT_VALID_H mask for lead units 0..5
!LEAD_BAR_MASK  = $1AAA   ; 6 B bar mask [3, 3, 3, 1, 3, 3]
!LEAD_UNIT_SLOT = $1AB0   ; 6 B UnitAddrTbl index [7, 8, 9, 10, 11, 15]
!PWM_BANK       = $1AC0   ; 5 x 16 B decade/section synth banks ($00/$10/$20/$30/$40)
!CHORD_VAL_L    = $1B26   ; 4 B UNIT_VALID_L masks for chords 0..3
!CHORD_VAL_H    = $1B2A   ; 4 B UNIT_VALID_H masks for chords 0..3
!CHORD_SLOT     = $1B2E   ; 4 B UnitAddrTbl index [0, 1, 12, 13]
!BASS_VAL_L     = $1B32   ; 4 B UNIT_VALID_L masks for bass 0..3
!BASS_VAL_H     = $1B36   ; 4 B UNIT_VALID_H masks for bass 0..3
!BASS_SLOT      = $1B3A   ; 4 B UnitAddrTbl index [2, 3, 2, 14]
!BAR_PATCH      = $1B40   ; 45 B per-bar patch bank offset ($00/$10/$20/$30/$40)
!OHSHIT_ARP     = $1B74   ; 4 B rising Am octave roots [45, 57, 69, 81] for b30 r8..14!
!FIR_MODE_SWP   = $1B78   ; 5 B ZP_FIR_SWEEP values for fir_mode 0..4
!FIR_MODE_VOL   = $1B7D   ; 5 B MVOL values for fir_mode 0..4
!FIR_MODE_STP   = $1B82   ; 5 B initial FIR step for fir_mode 0..4
!DRUM_VAL_L     = $1B87   ; 3 B UNIT_VALID_L masks for drum units 0..2
!DRUM_SLOT      = $1B8A   ; 3 B UnitAddrTbl slots [4, 5, 6]

; SRCN IDs
!SRCN_PULSE_12  = 1
!SRCN_PULSE_25  = 3
!SRCN_SAW       = 8
!SRCN_TRI       = 9
!SRCN_SINE      = 10
!SRCN_SLAP      = 11
!SRCN_KICK      = 12
!SRCN_SNARE     = 13
!SRCN_CRASH     = 14
!SRCN_TOM       = 15
!SRCN_STAB      = 16
!SRCN_OHAT      = 17

; ---- Zero Page State ($00..$77) ----
!ZP_ACK_SEQ     = $00
!ZP_PLAYING     = $01     ; 0=stopped, 1=playing, 2=fading
!ZP_BAR         = $02     ; 0=idle, 1..38=active bar, $FF=done
!ZP_ROW         = $03     ; 0..15
!ZP_SUBTICK     = $04     ; 0..5
!ZP_T0_ACC      = $05
!ZP_T0_NEED     = $06
!ZP_TICKS_NEW   = $07
!ZP_PWM_EN      = $08
!ZP_GLOBAL_TR   = $09
!ZP_VOICE_MASK  = $0A
!ZP_MVOL        = $0B
!ZP_IPC_SEQ     = $0C
!ZP_IPC_CMD     = $0D
!ZP_IPC_A1      = $0E
!ZP_IPC_A2      = $0F
!ZP_IPC_A3      = $10
!ZP_BULK_CNT_L  = $11
!ZP_BULK_CNT_H  = $12
!ZP_SNARE_TMR   = $13
!ZP_LEAD_SEQ    = $14
!ZP_LEAD_PUB    = $15
!ZP_KICK_ENVX   = $16
!ZP_LAST_ECHO   = $17
!ZP_FIR_STEP    = $18
!ZP_FIR_SWEEP   = $19
!ZP_FLG_CACHE   = $1A
!ZP_NON_MASK    = $1B
!ZP_DUCK_TMR    = $1C
!ZP_DUCK_ACT    = $1D
!ZP_BULK_DST_L  = $1E
!ZP_BULK_DST_H  = $1F

; Active Bar Arrangement Descriptor ($20..$27)
!ZP_F0          = $20     ; LEAD|ECHO|ARP|BASS|DRUMS|OCT_DBL|HALF_TIME|DBL_HATS
!ZP_F1          = $21     ; CRASH_R0|STAB_R0|RISER|REST_R15|STUTTER|FISSION|DROP_B4|FINAL
!ZP_CHORD_REF   = $22
!ZP_BASS_REF    = $23
!ZP_DRUM_REF    = $24
!ZP_LEAD_REF    = $25
!ZP_BAR_TR      = $26
!ZP_FX_CFG      = $27

; Scratch & DSP Setup ($28..$3F)
!ZP_PTR0_L      = $28
!ZP_PTR0_H      = $29
!ZP_KOFF        = $2C
!ZP_KON         = $2D
!ZP_TMP0        = $2E
!ZP_TMP1        = $2F
!ZP_TMP2        = $30
!ZP_TMP3        = $31
!ZP_VREG        = $32
!ZP_VOLL        = $33     ; Sequential 5 B ($33..$37) for compact ProgramVoiceCommon loop!
!ZP_VOLR        = $34
!ZP_PITCH_L     = $35
!ZP_PITCH_H     = $36
!ZP_SRCN        = $37
!ZP_DRUM_BITS   = $39
!ZP_BLIP_TMR    = $3A
!ZP_RISER_ACT   = $3B
!ZP_RISER_CLK   = $3C
!ZP_RISER_VOL   = $3D

; V0 Lead State ($40..$57)
!ZP_L_ACT       = $40
!ZP_L_MIDI      = $41
!ZP_L_FX        = $42
!ZP_L_AGE       = $43
!ZP_L_CUR_L     = $44
!ZP_L_CUR_H     = $45
!ZP_L_TGT_L     = $46
!ZP_L_TGT_H     = $47
!ZP_L_VIB_PH    = $48
!ZP_L_PWM_PH    = $49
!ZP_L_PWM_DIV   = $4A
!ZP_L_SRCN      = $4B
!ZP_L_VOL       = $4C
!ZP_L_DLY_NOTE  = $4D
!ZP_L_DLY_TMR   = $4E
!ZP_L_CUT_TMR   = $4F
!ZP_L_RET_PER   = $50
!ZP_L_RET_CNT   = $51
!ZP_L_LAST_MIDI = $52
!ZP_L_PWM_LOCK  = $53
!ZP_L_PORTA     = $54
!ZP_L_NOTE_CNT  = $55

; V1 Fake Echo 3-Row Delay Ring ($58..$63)
!ZP_ECHO_M0     = $58
!ZP_ECHO_M1     = $59
!ZP_ECHO_M2     = $5A
!ZP_ECHO_M3     = $5B
!ZP_ECHO_S0     = $5C
!ZP_ECHO_S1     = $5D
!ZP_ECHO_S2     = $5E
!ZP_ECHO_S3     = $5F
!ZP_ECHO_WR     = $60
!ZP_V1_ACT      = $61

; V2 Arp & V3 Bass State ($64..$75)
!ZP_ARP_ACT     = $64
!ZP_ARP_ROOT    = $65
!ZP_ARP_X       = $66
!ZP_ARP_Y       = $67
!ZP_ARP_STEP    = $68
!ZP_ARP_VOLL    = $69
!ZP_ARP_VOLR    = $6A
!ZP_B_ACT       = $70
!ZP_B_VOL       = $71
!ZP_PATCH_OFF   = $72     ; $00=1975 Analog, $10=1994 Arcade, $20=2029 SAW_64, $30=LSD Morph!
!ZP_CUR_ROW_L   = $73
!ZP_CUR_ROW_FX  = $74
!ZP_TOTAL_TR    = $75
!ZP_VIZ_PHASE   = $76     ; 0=SYNC, 1=VIZ_LO(V0..3), 2=VIZ_HI(V4..7)
!ZP_KICK_LATCH  = $77     ; 63 latched on V4 Kick KON for zero-latency SYNC!
!ZP_VIZ_PK0     = $78     ; 8 B ($78..$7F): peak-latched hardware VxENVX >> 4 (0..7)

org $0000
base $0200

; ============================================================================
; ENTRY POINT ($0200)
; ============================================================================
SpcEntry:
    clrp
    mov x, #$EF : mov sp, x

    ; Clear ZP $00..$7F
    mov a, #$00 : mov x, #$7F
.clr_zp:
    mov $00+x, a : dec x : bpl .clr_zp

    mov !ZP_VOICE_MASK, #$FF : mov !ZP_L_VOL, #96
    mov !ZP_L_SRCN, #!SRCN_PULSE_25 : mov !ZP_L_LAST_MIDI, #69
    mov a, #$00 : mov !UNIT_VALID_L, a : mov !UNIT_VALID_H, a

    mov x, #$00
.init_dsp:
    mov a, DspInitTbl+x : cmp a, #$FF : beq .init_dsp_done
    mov $f2, a : inc x : mov a, DspInitTbl+x : mov $f3, a : inc x
    bra .init_dsp
.init_dsp_done:

    mov !ZP_PTR0_L, #$00 : mov !ZP_PTR0_H, #$D0
    mov a, #$00
.clr_epg:
    mov y, #$00
.clr_elp:
    mov (!ZP_PTR0_L)+y, a : dbnz y, .clr_elp
    inc !ZP_PTR0_H : bne .clr_epg

    call WaitDspTwoSamples
    mov $f2, #$5C : mov $f3, #$00
    mov a, #$1E : call SetNoiseClock

    mov $f1, #$00 : mov $fa, #20 : mov $f1, #$01
    mov a, $fd

.wait_host_clr:
    mov a, $f4 : bne .wait_host_clr
    call PublishStatus

; ============================================================================
; MAIN LOOP: Poll 4-bit IPC ($F4[7:4]) + 400 Hz Timer 0 -> 60 Hz Ticks
; ============================================================================
MainLoop:
    mov a, $f4 : mov !ZP_TMP0, a
    xcn a : and a, #$0F : cmp a, !ZP_ACK_SEQ : beq .no_ipc
.wait_f4_stab:
    mov a, $f4 : cmp a, !ZP_TMP0 : beq .got_ipc
    mov !ZP_TMP0, a : bra .wait_f4_stab
.got_ipc:
    mov !ZP_IPC_CMD, a : and !ZP_IPC_CMD, #$0F
    xcn a : and a, #$0F : mov !ZP_IPC_SEQ, a
    call HandleIpcCmd

.no_ipc:
    mov a, $fd : beq MainLoop
    clrc : adc a, !ZP_T0_ACC : mov !ZP_T0_ACC, a
    mov a, !ZP_PLAYING : bne .t0_lp
    mov a, !ZP_BLIP_TMR : beq .clr_acc
    mov a, !ZP_T0_ACC : cmp a, #7 : bcc MainLoop
    call TickBlipDecay
.clr_acc:
    mov !ZP_T0_ACC, #$00 : bra MainLoop

.t0_lp:
    mov a, !ZP_T0_ACC : cmp a, !ZP_T0_NEED : bcc MainLoop
    setc : sbc a, !ZP_T0_NEED : mov !ZP_T0_ACC, a
    call ProcessTrackerTick
    mov x, !ZP_SUBTICK : mov a, !TICK_LEN+x : mov !ZP_T0_NEED, a
    bra .t0_lp

; ============================================================================
; PublishStatus (v4 3-Phase 8-Ch Hardware S-DSP ENVX Telemetry!)
;   $F4: (ack_seq << 4) | (row & $0F)  [100% unchanged]
;   $F5: bar (0=idle, 1..38, $FF=done) [100% unchanged]
;   $F6/$F7:
;     phase 0 (SYNC, subtick 0/3 & IPC):
;       $F6 = [0:1 | snare_hit:1 | kick_envx_6b:6]
;       $F7 = [lead_seq:2 | lead_pitch:6]
;     phase 1 (VIZ V0..V3, subtick 1/4):
;       $F6 = $80 | (PK0 << 3) | PK1
;       $F7 =       (PK2 << 3) | PK3   (then clears PK0..PK3)
;     phase 2 (VIZ V4..V7, subtick 2/5):
;       $F6 = $C0 | (PK4 << 3) | PK5
;       $F7 =       (PK6 << 3) | PK7   (then clears PK4..PK7)
; ============================================================================
PublishStatus:
    mov a, !ZP_VIZ_PHASE : bne .ps_viz

    ; ---- Phase 0: SYNC packet ($F6 bit 7 = 0) ----
    mov $f2, #$48 : mov a, $f3 : lsr a : and a, #$3F
    cmp a, !ZP_KICK_LATCH : bcs .ps_kl : mov a, !ZP_KICK_LATCH
.ps_kl:
    mov !ZP_KICK_LATCH, #$00
    mov y, !ZP_SNARE_TMR : beq .ps1 : or a, #$40
.ps1:
    mov $f6, a
    mov a, !ZP_LEAD_SEQ : and a, #$03 : xcn a : asl a : asl a : or a, !ZP_LEAD_PUB : mov $f7, a
    bra .ps_bar

.ps_viz:
    ; ---- Phase 1 (V0..3, tag=$80, X=0) or Phase 2 (V4..7, tag=$C0, X=4) ----
    mov x, #$00 : mov !ZP_TMP1, #$80
    cmp a, #$01 : beq .ps_vgo
    mov x, #$04 : mov !ZP_TMP1, #$C0
.ps_vgo:
    mov a, !ZP_VIZ_PK0+x : asl a : asl a : asl a : or a, !ZP_VIZ_PK0+1+x : or a, !ZP_TMP1 : mov $f6, a
    mov a, !ZP_VIZ_PK0+2+x : asl a : asl a : asl a : or a, !ZP_VIZ_PK0+3+x : mov $f7, a
    mov a, #$00
    mov !ZP_VIZ_PK0+x, a : mov !ZP_VIZ_PK0+1+x, a
    mov !ZP_VIZ_PK0+2+x, a : mov !ZP_VIZ_PK0+3+x, a

.ps_bar:
    mov $f5, !ZP_BAR
    mov a, !ZP_ACK_SEQ : xcn a : and a, #$F0
    mov !ZP_TMP0, !ZP_ROW : and !ZP_TMP0, #$0F : or a, !ZP_TMP0 : mov $f4, a
    ret

; SampleVizEnvx: Read real hardware S-DSP VxENVX ($08..$78) for all 8 voices -> peak-latch 0..7!
SampleVizEnvx:
    mov x, #$00 : mov y, #$08
.sv_lp:
    mov $f2, y : mov a, $f3 : xcn a : and a, #$07
    cmp a, !ZP_VIZ_PK0+x : bcc .sv_nx
    mov !ZP_VIZ_PK0+x, a
.sv_nx:
    mov a, y : clrc : adc a, #$10 : mov y, a
    inc x : cmp x, #$08 : bcc .sv_lp : ret

; ============================================================================
; HandleIpcCmd ($01..$07)
; ============================================================================
HandleIpcCmd:
    mov !ZP_IPC_A1, $f5 : mov !ZP_IPC_A2, $f6 : mov !ZP_IPC_A3, $f7
    mov a, !ZP_IPC_CMD : cmp a, #$08 : bcs AckDone
    asl a : mov x, a : jmp (CmdJumpTbl+x)
CmdSetCtrl:
    mov !ZP_GLOBAL_TR, !ZP_IPC_A1
    mov a, !ZP_IPC_A2 : beq AckDone : mov !ZP_VOICE_MASK, a
AckDone:
    mov !ZP_ACK_SEQ, !ZP_IPC_SEQ
    mov !ZP_VIZ_PHASE, #$00
    jmp PublishStatus
CmdJumpTbl:
    dw AckDone, CmdStart, CmdBlip, CmdStop, CmdSetFir, CmdUploadUnit, CmdUploadBulk, CmdSetCtrl

CmdStart:
    mov a, !ZP_IPC_A1 : bne .cs_ok : mov a, #$01
.cs_ok:
    mov !ZP_BAR, a
    mov a, !ZP_IPC_A2 : and a, #$01 : mov !ZP_PWM_EN, a
    mov a, #$00
    mov !ZP_ROW, a : mov !ZP_SUBTICK, a : mov !ZP_T0_ACC, a
    mov !ZP_DUCK_TMR, a : mov !ZP_DUCK_ACT, a : mov !ZP_SNARE_TMR, a : mov !ZP_FIR_SWEEP, a
    mov !ZP_ECHO_WR, a
    call ClearVoiceAct
    mov a, !TICK_LEN : mov !ZP_T0_NEED, a
    mov !ZP_PLAYING, #$01 : mov !ZP_LAST_ECHO, #$FF
    mov a, #$01 : mov !ZP_ECHO_M0, a : mov !ZP_ECHO_M1, a : mov !ZP_ECHO_M2, a : mov !ZP_ECHO_M3, a
    mov a, #$FF : call KoffPulse
    mov a, #$40 : call SetMvol
    mov a, $fd
    call LoadBarOrder
    call PlayRow
    mov !ZP_SUBTICK, #$01 : mov a, !TICK_LEN+1 : mov !ZP_T0_NEED, a
    bra AckDone

CmdBlip:
    bbc !ZP_VOICE_MASK.7, AckDone
    mov a, !ZP_IPC_A2 : bne .cb_v : mov a, #84
.cb_v:
    mov x, a
    mov a, !ZP_IPC_A3 : bne .cb_d : mov a, #$02
.cb_d:
    mov y, a
    mov a, !ZP_IPC_A1
    call FireBlip
    jmp AckDone

CmdStop:
    mov !ZP_PLAYING, #$00 : mov !ZP_BAR, #$00
    mov a, #$FF : call KoffPulse
    jmp AckDone

CmdSetFir:
    mov a, !ZP_IPC_A1 : cmp a, #$FF : beq .cf2 : call ApplyFirMode
.cf2:
    mov a, !ZP_IPC_A2 : cmp a, #$FF : beq .cf_e
    mov !ZP_LAST_ECHO, #$FF : call ApplyEchoCfg
.cf_e:
    jmp AckDone

; FireBlip: A = midi, X = vol, Y = dur_ticks (uses V1 if V7 riser active, else V7!)
FireBlip:
    mov !ZP_TMP0, a : mov !ZP_VOLL, x : mov !ZP_VOLR, x : mov !ZP_BLIP_TMR, y
    mov a, !ZP_RISER_ACT : bne .fb_v1
    and !ZP_NON_MASK, #$7F : call WriteNon
    mov !ZP_VREG, #$70 : mov a, #$80 : bra .fb_go
.fb_v1:
    mov !ZP_VREG, #$10 : mov a, #$02
.fb_go:
    mov !ZP_TMP1, a : call KoffPulse
    mov !ZP_SRCN, #!SRCN_PULSE_12
    mov a, !ZP_TMP0 : call ComputePulsePitchRaw
    call ProgramVoiceCommon
    mov a, !ZP_TMP1 : jmp WriteKonA

CmdUploadUnit:
    movw ya, !ZP_IPC_A1 : movw !ZP_PTR0_L, ya : movw !ZP_BULK_DST_L, ya
    mov !ZP_BULK_CNT_L, !ZP_IPC_A3 : mov !ZP_BULK_CNT_H, #$00
    call AckDone
    call ReceiveTriplets
    call MarkUnitValid
    jmp PublishStatus

CmdUploadBulk:
    movw ya, !ZP_IPC_A1 : movw !ZP_PTR0_L, ya
    call AckDone
    call WaitNextSeqPkt
    mov !ZP_BULK_CNT_L, $f5 : mov !ZP_BULK_CNT_H, $f6
    call AckDone
    call ReceiveTriplets
    jmp PublishStatus

WaitNextSeqPkt:
.wn_lp:
    mov a, $f4 : mov !ZP_TMP0, a : xcn a : and a, #$0F : cmp a, !ZP_ACK_SEQ : beq .wn_lp
.wn_st:
    mov a, $f4 : cmp a, !ZP_TMP0 : beq .wn_ok : mov !ZP_TMP0, a : bra .wn_st
.wn_ok:
    xcn a : and a, #$0F : mov !ZP_IPC_SEQ, a : ret

ReceiveTriplets:
    mov a, !ZP_BULK_CNT_L : or a, !ZP_BULK_CNT_H : beq .rt_done
    mov y, #$00
.rt_lp:
    call WaitNextSeqPkt
    mov a, $f5 : call StorePtr0Inc
    mov a, $f6 : call StorePtr0Inc
    mov a, $f7 : call StorePtr0Inc
    mov !ZP_ACK_SEQ, !ZP_IPC_SEQ
    mov a, !ZP_ACK_SEQ : xcn a : or a, !ZP_ROW : mov $f4, a
    decw !ZP_BULK_CNT_L : bne .rt_lp
.rt_done:
    ret

StorePtr0Inc:
    mov (!ZP_PTR0_L)+y, a : incw !ZP_PTR0_L : ret

MarkUnitValid:
    mov x, #$00 : mov !ZP_TMP0, #$01 : mov !ZP_TMP1, #$00
.mv_lp:
    mov a, !UNIT_ADDR_TBL+x : cmp a, !ZP_BULK_DST_L : bne .mv_nx
    mov a, !UNIT_ADDR_TBL+1+x : cmp a, !ZP_BULK_DST_H : bne .mv_nx
    mov a, !UNIT_VALID_L : or a, !ZP_TMP0 : mov !UNIT_VALID_L, a
    mov a, !UNIT_VALID_H : or a, !ZP_TMP1 : mov !UNIT_VALID_H, a : ret
.mv_nx:
    asl !ZP_TMP0 : rol !ZP_TMP1
    inc x : inc x : cmp x, #32 : bcc .mv_lp : ret

LoadUnitPtr:
    mov a, x : asl a : mov x, a
    mov a, !UNIT_ADDR_TBL+x : mov !ZP_PTR0_L, a
    mov a, !UNIT_ADDR_TBL+1+x : mov !ZP_PTR0_H, a : ret

ClearVoiceAct:
    mov a, #$00
    mov !ZP_L_ACT, a : mov !ZP_V1_ACT, a : mov !ZP_ARP_ACT, a
    mov !ZP_B_ACT, a : mov !ZP_RISER_ACT, a : mov !ZP_LEAD_PUB, a : ret

; ============================================================================
; ProcessTrackerTick: Exact 60 Hz (6 ticks/row, 96 ticks/bar)
; ============================================================================
ProcessTrackerTick:
    mov a, !ZP_SNARE_TMR : beq .pt1 : dec !ZP_SNARE_TMR
.pt1:
    call TickBlipDecay
    mov a, !ZP_SUBTICK : bne .pt_sub
    inc !ZP_ROW
    mov a, !ZP_BAR : cmp a, #45 : bne .pt_chk16
    mov a, !ZP_ROW : cmp a, #$08 : bcc .pt_play
    mov !ZP_PLAYING, #$00 : mov !ZP_BAR, #$FF : mov !ZP_ROW, #$00
    mov a, #$00 : call SetMvolEcho
    mov a, #$FF : call KoffPulse : mov !ZP_VIZ_PHASE, #$00 : jmp PublishStatus

.pt_chk16:
    mov a, !ZP_ROW : cmp a, #16 : bcc .pt_play
    mov !ZP_ROW, #$00 : inc !ZP_BAR : call LoadBarOrder
.pt_play:
    call PlayRow : mov !ZP_SUBTICK, #$01
    call SampleVizEnvx : mov !ZP_VIZ_PHASE, #$00 : jmp PublishStatus

.pt_sub:
    call Update60HzEffects
    call SampleVizEnvx
    ; phase = subtick % 3: subtick 1->1, 2->2, 3->0, 4->1, 5->2 (exact 20 Hz per phase!)
    mov a, !ZP_SUBTICK : cmp a, #$03 : bcc .pt_ph : setc : sbc a, #$03
.pt_ph:
    mov !ZP_VIZ_PHASE, a
    inc !ZP_SUBTICK : mov a, !ZP_SUBTICK : cmp a, #$06 : bcc .pt_pub
    mov !ZP_SUBTICK, #$00
.pt_pub:
    jmp PublishStatus

TickBlipDecay:
    mov a, !ZP_BLIP_TMR : beq .tb_r
    dec !ZP_BLIP_TMR : bne .tb_r
    mov a, #$80 : mov y, !ZP_RISER_ACT : beq .tb_k : mov a, #$02
.tb_k:
    jmp KoffPulse
.tb_r: ret

; ============================================================================
; LoadBarOrder, ApplyEchoCfg, ApplyFirMode, WriteFirTaps
; ============================================================================
LoadBarOrder:
    ; Stop any previous bar's V7 hardware-noise riser cleanly on the new downbeat!
    mov a, !ZP_RISER_ACT : beq .lbo_nr
    call StopRiserV7
.lbo_nr:
    mov a, !ZP_BAR : beq .lbo_r : cmp a, #46 : bcs .lbo_r
    dec a : mov y, #$08 : mul ya
    clrc : adc a, #$20 : mov !ZP_PTR0_L, a
    mov a, y : adc a, #$16 : mov !ZP_PTR0_H, a
    mov y, #$00
.lbo_cp:
    mov a, (!ZP_PTR0_L)+y : mov !ZP_F0+y, a : inc y : cmp y, #$08 : bcc .lbo_cp
    mov x, !ZP_BAR : mov a, !BAR_PATCH-1+x : mov !ZP_PATCH_OFF, a
    clrc : mov a, !ZP_BAR_TR : adc a, !ZP_GLOBAL_TR : mov !ZP_TOTAL_TR, a
    mov a, !ZP_FX_CFG : lsr a : lsr a : lsr a : and a, #$03 : call ApplyEchoCfg
    mov a, !ZP_FX_CFG : and a, #$07 : jmp ApplyFirMode
.lbo_r: ret

ApplyEchoCfg:
    cmp a, !ZP_LAST_ECHO : beq .ae_r
    mov !ZP_LAST_ECHO, a : asl a : asl a : mov x, a
    mov a, !ECHO_PRESETS+x   : mov $f2, #$0D : mov $f3, a
    mov a, !ECHO_PRESETS+1+x : mov $f2, #$2C : mov $f3, a
    mov a, !ECHO_PRESETS+2+x : mov $f2, #$3C : mov $f3, a
    mov a, !ECHO_PRESETS+3+x : mov $f2, #$4D : mov $f3, a
.ae_r: ret

ApplyFirMode:
    cmp a, #$03 : beq .af_ret : mov x, a
    mov a, !FIR_MODE_SWP+x : mov !ZP_FIR_SWEEP, a
    mov a, !FIR_MODE_VOL+x : call SetMvol
    mov a, !FIR_MODE_STP+x : mov !ZP_FIR_STEP, a
    bra WriteFirTaps
.af_ret: ret
WriteFirTaps:
    mov a, !ZP_FIR_STEP : cmp a, #18 : bcc .wf_ok : mov a, #16
.wf_ok:
    asl a : asl a : asl a : mov x, a : mov y, #$0F
.wf_lp:
    mov a, !FIR_SWEEP+x : mov $f2, y : mov $f3, a
    inc x : mov a, y : clrc : adc a, #$10 : mov y, a : bpl .wf_lp
    ret

; ============================================================================
; PlayRow: Full 8-Voice Row Sequencer (v8: 40.5 bars, Twist Silence, OH SHIT!)
; ============================================================================
PlayRow:
    mov !ZP_KOFF, #$00 : mov !ZP_KON, #$00 : mov !ZP_DRUM_BITS, #$00

    mov a, !ZP_FIR_SWEEP : beq .pr_tail
    cmp a, #$02 : beq .pr_fsw_dn
    ; FIR_SWEEP_UP (b15 T-800 arrival: step 4..16, MVOL $31..$40!)
    mov a, !ZP_ROW : clrc : adc a, #$04 : cmp a, #17 : bcc .pr_fsu1 : mov a, #16
.pr_fsu1:
    mov !ZP_FIR_STEP, a : call WriteFirTaps
    mov a, !ZP_ROW : clrc : adc a, #$31 : call SetMvol : bra .pr_tail
.pr_fsw_dn:
    ; FIR_SWEEP_DOWN (b18 MRI laser -> b19 Twist Break: step 15..0, MVOL $40..$22!)
    mov a, #15 : setc : sbc a, !ZP_ROW : mov !ZP_FIR_STEP, a : call WriteFirTaps
    mov a, !ZP_FIR_STEP : asl a : clrc : adc a, #$22 : call SetMvol

.pr_tail:
    mov a, !ZP_BAR : cmp a, #45 : bne .pr_b25
    mov a, !ZP_ROW : bne .pr_tf
    ; Echoing final token blip pitched to composed tonic (CHORDS_A[0] + 24 + transpose)!
    mov a, $1000 : clrc : adc a, #24 : clrc : adc a, !ZP_TOTAL_TR
    mov x, #78 : mov y, #$02 : jmp FireBlip
.pr_tf:
    cmp a, #$04 : bcc .pr_ret0
    mov a, !ZP_MVOL : setc : sbc a, #12 : bcs .pr_tfo : mov a, #$00
.pr_tfo:
    jmp SetMvolEcho
.pr_ret0: ret

.pr_b25:
    ; Bar 29 r8..15: 0.8 s razor-sharp anechoic dead-silence vacuum right before OH SHIT!
    cmp a, #29 : bne .pr_b26
    mov a, !ZP_ROW : cmp a, #$08 : bcc .pr_norm : bne .pr_ret0
    call ClearVoiceAct : mov !ZP_LAST_ECHO, #$FF
    mov a, #$00 : call SetMvolEcho : mov a, #$FF : jmp KoffPulse

.pr_b26:
    cmp a, #30 : bne .pr_r15 : jmp PlayBar26OhShit

.pr_r15:
    bbc !ZP_F1.3, .pr_fin40
    mov a, !ZP_ROW : cmp a, #15 : bne .pr_fin40
    call ClearVoiceAct : mov a, #$FF : jmp KoffPulse

.pr_fin40:
    bbc !ZP_F1.7, .pr_norm
    mov a, !ZP_ROW : bne .pr_ret0
    mov a, $1000 : setc : sbc a, #24 : clrc : adc a, !ZP_TOTAL_TR : mov y, a
    mov a, #!SRCN_SLAP : jmp FireImpactSlam

.pr_norm:
    bbc !ZP_F1.2, .pr_no_r
    mov a, !ZP_ROW : cmp a, #$08 : bne .pr_no_r
    call StartNoiseRiser
.pr_no_r:
    call ComputeRowDrums
    call FetchLeadRow
    call BuildKoffMask
    mov a, !ZP_KOFF : beq .pr_p2 : call KoffPulse
.pr_p2:
    call ProcessV0Lead
    call ProcessV1EchoOrDouble
    call ProcessV2Arp
    call ProcessV3Bass
    call ProcessV4ToV7DrumsAndFx
    call WriteNon
    mov a, !ZP_KON : and a, !ZP_VOICE_MASK : beq .pr_done
    jmp WriteKonA
.pr_done: ret

; Bar 26: OH SHIT! r0..7 colossal slam+SAW drone -> r8..14 acid riser+arp+snare -> r15 rest!
PlayBar26OhShit:
    mov a, !ZP_ROW : bne .b26r
    mov a, #!SRCN_SAW : mov y, #45 : jmp FireImpactSlam
.b26r:
    cmp a, #15 : bne .b26b
    call ClearVoiceAct : mov a, #$FF : jmp KoffPulse
.b26b:
    cmp a, #$08 : bcc .b26_ret
    bne .b26s
    call StartNoiseRiser
.b26s:
    mov a, !ZP_ROW : cmp a, #12 : bcs .b26sn
    bbs !ZP_ROW.0, .b26_ret
.b26sn:
    mov a, #$60 : call KoffPulse
    mov a, !ZP_ROW : asl a : asl a : asl a : setc : sbc a, #32
    call TriggerSnareA
    bbs !ZP_ROW.0, .b26k
    mov a, #$04 : call KoffPulse
    mov a, !ZP_ROW : lsr a : setc : sbc a, #$04 : mov x, a
    mov a, !OHSHIT_ARP+x : mov !ZP_ARP_ROOT, a : mov !ZP_ARP_X, #$03 : mov !ZP_ARP_Y, #$07
    call TriggerArpVoice
.b26k:
    call WriteNon
    mov a, !ZP_KON : and a, !ZP_VOICE_MASK : jmp WriteKonA
.b26_ret: ret

; FireImpactSlam: Shared colossal hit for b26 OH SHIT (SAW_64 A2) & b40 FINAL_STAB (SLAP tonic)!
;   In: A = V3 bass SRCN, Y = V3 bass MIDI note
FireImpactSlam:
    mov !ZP_TMP0, a : mov !ZP_TMP1, y
    mov a, #$FF : call KoffPulse
    and !ZP_NON_MASK, #$3F : call WriteNon
    mov !ZP_VREG, #$40 : mov !ZP_SRCN, #!SRCN_KICK : mov a, #104 : call ProgOneShotMono
    mov !ZP_VREG, #$50 : mov !ZP_SRCN, #!SRCN_TOM : mov a, #80 : mov y, #$09 : call ProgMonoPitch
    mov !ZP_VREG, #$30 : mov !ZP_SRCN, !ZP_TMP0 : mov !ZP_VOLL, #92 : mov !ZP_VOLR, #92
    mov a, !ZP_TMP1 : call ComputeWave64PitchRaw : call ProgramVoiceCommon
    mov a, #$60 : call ProgCrashVoice : call ProgStabV7 : mov a, #$F8 : jmp WriteKonA

StartNoiseRiser:
    bbc !ZP_VOICE_MASK.7, .snr_r
    mov !ZP_RISER_ACT, #$01 : mov !ZP_RISER_CLK, #$0A : mov !ZP_RISER_VOL, #10
    or !ZP_NON_MASK, #$80 : call WriteNon
    mov !ZP_VREG, #$70 : mov !ZP_SRCN, #!SRCN_PULSE_12
    mov a, #10 : call ProgOneShotMono
    mov y, #$75 : mov a, #$8F : mov x, #$E0 : call SetVoiceAdsr
    mov a, #$80 : jmp WriteKonA
.snr_r: ret

StopRiserV7:
    mov !ZP_RISER_ACT, #$00 : and !ZP_NON_MASK, #$7F : call WriteNon
    mov a, #$80 : jmp KoffPulse

; ============================================================================
; ComputeRowDrums
; ============================================================================
ComputeRowDrums:
    bbc !ZP_F1.5, .crd_b22
    mov !ZP_DRUM_BITS, #$02 : ret
.crd_b22:
    bbc !ZP_F1.6, .crd_std
    mov a, !ZP_ROW : cmp a, #12 : bcs .crd_r
.crd_std:
    bbc !ZP_F0.4, .crd_r
    mov a, !ZP_DRUM_REF : xcn a : and a, #$03 : mov x, a
    mov a, !DRUM_VAL_L+x : and a, !UNIT_VALID_L : bne .crd_ok : mov x, #$00
.crd_ok:
    mov !ZP_TMP1, x
    mov a, !DRUM_SLOT+x : mov x, a : call LoadUnitPtr
    mov y, !ZP_ROW : mov a, !ZP_TMP1 : cmp a, #$02 : beq .crd_rd
    mov a, !ZP_DRUM_REF : and a, #$03 : xcn a : clrc : adc a, !ZP_ROW : mov y, a
.crd_rd:
    mov a, (!ZP_PTR0_L)+y : mov !ZP_TMP0, a
    bbc !ZP_F0.7, .crd_s
    mov a, !ZP_TMP0 : and a, #$0A : bne .crd_s
    or !ZP_TMP0, #$04
.crd_s:
    mov !ZP_DRUM_BITS, !ZP_TMP0
    mov a, !ZP_ROW : bne .crd_r
    bbc !ZP_F1.0, .crd_r
    or !ZP_DRUM_BITS, #$10
.crd_r: ret

; ============================================================================
; FetchLeadRow (table-driven 5-unit resolver with automatic fallback!)
; ============================================================================
FetchLeadRow:
    mov !ZP_CUR_ROW_L, #$00 : mov !ZP_CUR_ROW_FX, #$00
    bbc !ZP_F0.0, .fl_r
    mov !ZP_TMP2, !ZP_ROW
    bbc !ZP_F0.6, .fl_res
    bbs !ZP_ROW.0, .fl_r
    mov a, !ZP_ROW : lsr a : mov !ZP_TMP2, a
.fl_res:
    mov a, !ZP_LEAD_REF : xcn a : and a, #$0F : cmp a, #$06 : bcc .fl_uok : mov a, #$00
.fl_uok:
    mov x, a : mov a, !LEAD_VAL_MASK+x : beq .fl_use
    and a, !UNIT_VALID_H : bne .fl_use
    mov x, #$00
.fl_use:
    mov a, !LEAD_BAR_MASK+x : and a, !ZP_LEAD_REF : mov !ZP_TMP0, a
    mov a, !LEAD_UNIT_SLOT+x : mov x, a : call LoadUnitPtr
    mov a, !ZP_TMP0 : xcn a : clrc : adc a, !ZP_TMP2 : asl a : mov y, a
    mov a, (!ZP_PTR0_L)+y : mov !ZP_CUR_ROW_L, a : inc y
    mov a, (!ZP_PTR0_L)+y : mov !ZP_CUR_ROW_FX, a
.fl_r: ret

; ============================================================================
; BuildKoffMask
; ============================================================================
BuildKoffMask:
    mov a, !ZP_CUR_ROW_L : beq .bk_v1
    cmp a, #$01 : beq .bk_v0k
    mov a, !ZP_CUR_ROW_FX : and a, #$F0
    cmp a, #$30 : beq .bk_v1 : cmp a, #$D0 : beq .bk_v1
.bk_v0k:
    or !ZP_KOFF, #$01
.bk_v1:
    bbc !ZP_F0.1, .bk_v2
    bbc !ZP_F0.5, .bk_v1r
    bbc !ZP_KOFF.0, .bk_v2
    or !ZP_KOFF, #$02 : bra .bk_v2
.bk_v1r:
    mov a, !ZP_ECHO_WR : inc a : and a, #$03 : mov x, a
    mov a, !ZP_ECHO_M0+x : beq .bk_v2 : or !ZP_KOFF, #$02
.bk_v2:
    bbs !ZP_F0.2, .bk_v2on
    mov a, !ZP_ARP_ACT : beq .bk_v3
    or !ZP_KOFF, #$04 : mov !ZP_ARP_ACT, #$00 : bra .bk_v3
.bk_v2on:
    call CheckArpRow : bne .bk_v3 : or !ZP_KOFF, #$04
.bk_v3:
    call FetchBassByte : mov !ZP_TMP3, a : beq .bk_dr : or !ZP_KOFF, #$08
.bk_dr:
    mov y, !ZP_DRUM_BITS : beq .bk_d7c
    bbc !ZP_DRUM_BITS.0, .bk_d5 : or !ZP_KOFF, #$10
.bk_d5:
    bbc !ZP_DRUM_BITS.1, .bk_d6 : or !ZP_KOFF, #$60
.bk_d6:
    mov a, y : and a, #$0C : beq .bk_d7 : or !ZP_KOFF, #$40
.bk_d7:
    mov a, y : and a, #$F0 : bne .bk_d7k
.bk_d7c:
    mov a, !ZP_ROW : bne .bk_r
    bbc !ZP_F1.1, .bk_r
.bk_d7k:
    or !ZP_KOFF, #$80
.bk_r: ret

; ============================================================================
; ProcessV0Lead
; ============================================================================
ProcessV0Lead:
    mov a, #$00
    mov !ZP_L_DLY_TMR, a : mov !ZP_L_CUT_TMR, a : mov !ZP_L_RET_PER, a : mov !ZP_L_PORTA, a
    mov !ZP_TMP0, !ZP_CUR_ROW_L
    mov a, !ZP_CUR_ROW_FX : mov !ZP_L_FX, a
    and a, #$0F : mov !ZP_TMP1, a ; low nibble arg cached once!
    mov a, !ZP_L_FX : and a, #$F0
    cmp a, #$C0 : bne .v0f1 : mov a, !ZP_TMP1 : asl a : asl a : asl a : mov !ZP_L_VOL, a : bra .v0fd
.v0f1:
    cmp a, #$E0 : bne .v0f2 : mov !ZP_L_CUT_TMR, !ZP_TMP1 : bra .v0fd
.v0f2:
    cmp a, #$90 : bne .v0f3 : mov !ZP_L_RET_PER, !ZP_TMP1 : mov !ZP_L_RET_CNT, !ZP_TMP1 : bra .v0fd
.v0f3:
    cmp a, #$D0 : bne .v0f4
    mov a, !ZP_TMP1 : beq .v0fd
    mov !ZP_L_DLY_TMR, a : mov !ZP_L_DLY_NOTE, !ZP_TMP0 : ret
.v0f4:
    cmp a, #$F0 : bne .v0f5 : mov a, !ZP_TMP1 : and a, #$07 : mov !ZP_L_SRCN, a : mov !ZP_L_PWM_LOCK, #$01 : bra .v0fd
.v0f5:
    cmp a, #$30 : bne .v0fd : mov !ZP_L_PORTA, !ZP_TMP1
.v0fd:
    mov a, !ZP_TMP0 : bne .v0nh : ret
.v0nh:
    cmp a, #$01 : bne .v0n
    mov !ZP_L_ACT, #$00 : mov !ZP_LEAD_PUB, #$00 : ret
.v0n:
    mov !ZP_L_MIDI, a : mov !ZP_L_LAST_MIDI, a
    inc !ZP_LEAD_SEQ
    clrc : adc a, !ZP_TOTAL_TR
    cmp a, #48 : bcs .v0p1 : mov a, #48
.v0p1:
    cmp a, #111 : bcc .v0p2 : mov a, #110
.v0p2:
    setc : sbc a, #47 : mov !ZP_LEAD_PUB, a

    mov a, !ZP_L_PORTA : beq .v0sr
    mov a, !ZP_L_ACT : bne .v0pcalc
.v0sr:
    inc !ZP_L_NOTE_CNT
    mov a, !ZP_L_PWM_LOCK : bne .v0sok
    mov a, !ZP_L_PWM_PH : mov y, !ZP_PWM_EN : bne .v0sp : mov a, !ZP_L_NOTE_CNT
.v0sp:
    and a, #$0F : or a, !ZP_PATCH_OFF : mov x, a : mov a, !PWM_BANK+x : mov !ZP_L_SRCN, a
.v0sok:
    mov !ZP_L_PWM_LOCK, #$00
.v0pcalc:
    mov !ZP_SRCN, !ZP_L_SRCN
    mov a, !ZP_L_MIDI : clrc : adc a, !ZP_TOTAL_TR : call ComputeLeadPitch
    movw ya, !ZP_PITCH_L : movw !ZP_L_TGT_L, ya
    mov a, !ZP_L_PORTA : beq .v0tr
    mov a, !ZP_L_ACT : bne .v0r
.v0tr:
    movw ya, !ZP_L_TGT_L : movw !ZP_L_CUR_L, ya
    mov !ZP_L_ACT, #$01 : mov !ZP_L_AGE, #$00 : mov !ZP_L_VIB_PH, #$00
    mov !ZP_VREG, #$00
    mov a, !ZP_L_VOL
    mov y, !ZP_PATCH_OFF : cmp y, #$40 : bne .v0v : lsr a
.v0v:
    mov !ZP_VOLR, a : setc : sbc a, #$06 : mov !ZP_VOLL, a
    call ProgramVoiceCommon : or !ZP_KON, #$01
.v0r: ret

; ============================================================================
; ProcessV1EchoOrDouble
; ============================================================================
ProcessV1EchoOrDouble:
    mov x, !ZP_ECHO_WR
    mov a, !ZP_CUR_ROW_L : mov !ZP_ECHO_M0+x, a
    mov a, !ZP_L_SRCN : mov !ZP_ECHO_S0+x, a
    mov a, !ZP_ECHO_WR : inc a : and a, #$03 : mov !ZP_ECHO_WR, a
    mov x, a : mov a, !ZP_ECHO_M0+x : mov !ZP_TMP0, a
    mov a, !ZP_ECHO_S0+x : mov !ZP_TMP1, a

    bbc !ZP_F0.1, .v1r
    bbs !ZP_F0.5, .v1od

    mov a, !ZP_TMP0 : beq .v1r : cmp a, #$01 : beq .v1off
    clrc : adc a, !ZP_TOTAL_TR
    mov !ZP_SRCN, !ZP_TMP1 : mov !ZP_VOLL, #20 : mov !ZP_VOLR, #54 : bra .v1go
.v1od:
    mov a, !ZP_CUR_ROW_L : beq .v1r : cmp a, #$01 : beq .v1off
    clrc : adc a, !ZP_TOTAL_TR : clrc : adc a, #12
    cmp a, #106 : bcc .v1ok : mov a, #105
.v1ok:
    ; Sweet PULSE_25 octave double on Bar 24+ climax (fuller & richer than thin 12.5%!)
    mov !ZP_SRCN, #!SRCN_PULSE_25 : mov !ZP_VOLL, #30 : mov !ZP_VOLR, #64
.v1go:
    call ComputeLeadPitch
    mov !ZP_VREG, #$10 : mov !ZP_V1_ACT, #$01
    call ProgramVoiceCommon : or !ZP_KON, #$02 : ret
.v1off:
    mov !ZP_V1_ACT, #$00
.v1r: ret

; ============================================================================
; ProcessV2Arp (60 Hz 0xy chord arpeggiator, 12.5% pulse, pan L!)
; ============================================================================
ProcessV2Arp:
    bbc !ZP_F0.2, .v2r
    call CheckArpRow : bne .v2r
    call LoadChordPtr
    mov a, !ZP_CHORD_REF : and a, #$03 : asl a
    mov !ZP_TMP0, !ZP_ROW : cmp !ZP_TMP0, #$08 : bcc .v2h0 : inc a
.v2h0:
    asl a : mov y, a
    mov a, (!ZP_PTR0_L)+y : cmp a, #$FF : beq .v2off
    clrc : adc a, !ZP_TOTAL_TR : mov !ZP_ARP_ROOT, a
    bbc !ZP_FX_CFG.7, .v2no
    bbc !ZP_F1.3, .v2oct ; b14 bridge (REST_R15): drop arp down an octave on r8..14!
    mov a, !ZP_ROW : cmp a, #$08 : bcs .v2no
.v2oct:
    mov a, !ZP_ARP_ROOT : clrc : adc a, #12 : mov !ZP_ARP_ROOT, a
.v2no:
    inc y
    mov a, (!ZP_PTR0_L)+y : mov !ZP_TMP0, a
    xcn a : and a, #$0F : mov !ZP_ARP_X, a
    mov a, !ZP_TMP0 : and a, #$0F : mov !ZP_ARP_Y, a
    bra TriggerArpVoice
.v2off:
    mov !ZP_ARP_ACT, #$00
.v2r: ret
TriggerArpVoice:
    mov !ZP_ARP_STEP, #$00 : mov !ZP_ARP_ACT, #$01
    mov !ZP_VREG, #$20 : mov !ZP_SRCN, #!SRCN_PULSE_12
    mov !ZP_ARP_VOLL, #58 : mov !ZP_ARP_VOLR, #20
    mov a, !ZP_PATCH_OFF : cmp a, #$40 : bne .v2p
    ; Patch 4 ($40 = Twist Break): dreamy soft velvet TRI_64 arp!
    mov !ZP_SRCN, #!SRCN_TRI : mov !ZP_ARP_VOLL, #36 : mov !ZP_ARP_VOLR, #20
.v2p:
    mov !ZP_VOLL, !ZP_ARP_VOLL : mov !ZP_VOLR, !ZP_ARP_VOLR
    mov a, !ZP_ARP_ROOT : call ComputeLeadPitch : call ProgramVoiceCommon
    mov y, #$25 : mov a, #$CF : mov x, #$A8 : call SetVoiceAdsr
    or !ZP_KON, #$04 : ret

; ============================================================================
; FetchBassByte & ProcessV3Bass
; ============================================================================
FetchBassByte:
    bbc !ZP_F1.5, .fb_en
    mov a, !ZP_ROW : cmp a, #$08 : bcs .fb_f1 : mov a, #$00 : ret
.fb_f1:
    cmp a, #15 : bcs .fb_z
    bbs !ZP_ROW.0, .fb_fh : mov a, #45 : ret
.fb_fh:
    mov a, #$B9 : ret
.fb_en:
    bbc !ZP_F0.3, .fb_z
.fb_n:
    mov a, !ZP_BASS_REF : xcn a : and a, #$03
    cmp a, #$02 : beq .fb_sub
    mov x, a
    mov a, !BASS_VAL_L+x : and a, !UNIT_VALID_L : bne .fb_ok
    mov a, !BASS_VAL_H+x : and a, !UNIT_VALID_H : bne .fb_ok
    mov x, #$00
.fb_ok:
    mov a, !BASS_SLOT+x : mov x, a
    call LoadUnitPtr
    mov a, !ZP_BASS_REF : and a, #$03 : xcn a : clrc : adc a, !ZP_ROW : mov y, a
    mov a, (!ZP_PTR0_L)+y : ret
.fb_sub:
    mov a, !ZP_ROW : and a, #$07 : bne .fb_z
    mov a, !ZP_CHORD_REF : and a, #$03 : asl a
    mov !ZP_TMP0, !ZP_ROW : cmp !ZP_TMP0, #$08 : bcc .fbs0 : inc a
.fbs0:
    asl a : mov y, a : call LoadChordPtr
    mov a, (!ZP_PTR0_L)+y : cmp a, #$FF : beq .fb_rest
    setc : sbc a, #24 : ret
.fb_rest: mov a, #$01 : ret
.fb_z:    mov a, #$00 : ret

ProcessV3Bass:
    mov a, !ZP_TMP3 : beq .v3r : cmp a, #$01 : bne .v3n
    mov !ZP_B_ACT, #$00 : ret
.v3n:
    mov !ZP_B_VOL, #86 : mov !ZP_TMP0, a
    and a, #$80 : beq .v3na : mov !ZP_B_VOL, #102
.v3na:
    mov a, !ZP_TMP0 : and a, #$7F : clrc : adc a, !ZP_TOTAL_TR
    call ComputeWave64PitchRaw
    mov a, !ZP_FX_CFG : lsr a : lsr a : lsr a : lsr a : lsr a : and a, #$03
    mov x, a : mov a, !BASS_INST_TBL+x : mov !ZP_SRCN, a
    mov !ZP_VREG, #$30 : mov !ZP_VOLL, !ZP_B_VOL : mov !ZP_VOLR, !ZP_B_VOL
    mov !ZP_B_ACT, #$01 : call ProgramVoiceCommon : or !ZP_KON, #$08
.v3r: ret

; ============================================================================
; ProcessV4ToV7DrumsAndFx
; ============================================================================
ProcessV4ToV7DrumsAndFx:
    bbc !ZP_DRUM_BITS.0, .pd5
    mov !ZP_VREG, #$40 : mov !ZP_SRCN, #!SRCN_KICK : mov a, #104 : call ProgOneShotMono
    or !ZP_KON, #$10
    mov !ZP_DUCK_TMR, #$03 : mov a, #$01 : call SetDuckState

.pd5:
    bbc !ZP_DRUM_BITS.1, .pd6_oh
    mov a, #84 : bbc !ZP_F1.5, .pdsn_v
    mov a, !ZP_ROW : asl a : asl a : clrc : adc a, #14 ; smooth Fission crescendo 14..70!
.pdsn_v:
    call TriggerSnareA : bra .pd7

.pd6_oh:
    bbc !ZP_DRUM_BITS.3, .pd6_ch
    and !ZP_NON_MASK, #$BF : mov !ZP_VREG, #$60 : mov !ZP_SRCN, #!SRCN_OHAT
    mov !ZP_VOLL, #36 : mov !ZP_VOLR, #48 : mov !ZP_PITCH_L, #$00 : mov !ZP_PITCH_H, #$0C
    call ProgramVoiceCommon : or !ZP_KON, #$40 : bra .pd7

.pd6_ch:
    bbc !ZP_DRUM_BITS.2, .pd7
    mov a, !ZP_RISER_ACT : bne .pd7
    mov a, #$1E : call SetNoiseClock : call PrepV6Noise
    mov !ZP_VOLL, #26 : mov !ZP_VOLR, #38 : call ProgramOneShot1000
    mov y, #$65 : mov a, #$FF : mov x, #$1A : call SetVoiceAdsr
    or !ZP_KON, #$40

.pd7:
    mov a, !ZP_ROW : bne .pd7_cr
    bbc !ZP_F1.1, .pd7_cr
    call ProgStabV7 : or !ZP_KON, #$80
    bbc !ZP_DRUM_BITS.4, .pd_r
    and !ZP_NON_MASK, #$BF : mov a, #$60 : call ProgCrashVoice : or !ZP_KON, #$40 : ret

.pd7_cr:
    bbc !ZP_DRUM_BITS.4, .pd7_tm
    call ClrV7Riser
    mov a, #$70 : call ProgCrashVoice : or !ZP_KON, #$80 : ret

.pd7_tm:
    mov a, !ZP_DRUM_BITS : and a, #$E0 : beq .pd_r
    call ClrV7Riser
    mov !ZP_VREG, #$70 : mov !ZP_SRCN, #!SRCN_TOM
    mov a, !ZP_DRUM_BITS : mov y, #$0A : asl a : bcs .pd7_tg
    mov y, #$0E : asl a : bcs .pd7_tg : mov y, #$13
.pd7_tg:
    mov a, #68 : call ProgMonoPitch : or !ZP_KON, #$80
.pd_r: ret

; TriggerSnareA: Shared V5 BRR Snare + V6 Noise Snap (In: A = snare vol)
TriggerSnareA:
    mov !ZP_SNARE_TMR, #$03 : mov !ZP_TMP1, a
    mov !ZP_VREG, #$50 : mov !ZP_SRCN, #!SRCN_SNARE : call ProgOneShotMono
    or !ZP_KON, #$20
    mov a, !ZP_RISER_ACT : bne .tsn_n : mov a, #$18 : call SetNoiseClock
.tsn_n:
    call PrepV6Noise
    mov a, !ZP_TMP1 : lsr a : call ProgOneShotMono
    mov y, #$65 : mov a, #$DF : mov x, #$10 : call SetVoiceAdsr
    or !ZP_KON, #$40 : ret

ClrV7Riser:
    mov !ZP_RISER_ACT, #$00 : and !ZP_NON_MASK, #$7F : ret

ProgCrashVoice:
    mov !ZP_VREG, a : mov !ZP_SRCN, #!SRCN_CRASH
    mov !ZP_VOLL, #54 : mov !ZP_VOLR, #66
    mov !ZP_PITCH_L, #$00 : mov !ZP_PITCH_H, #$08 : jmp ProgramVoiceCommon

ProgStabV7:
    call ClrV7Riser
    mov !ZP_VREG, #$70 : mov !ZP_SRCN, #!SRCN_STAB : mov !ZP_VOLL, #88 : mov !ZP_VOLR, #88
    mov !ZP_PITCH_L, #$00 : mov !ZP_PITCH_H, #$0C
    mov a, !ZP_TOTAL_TR : beq .ps7g
    mov !ZP_PITCH_L, #$74 : mov !ZP_PITCH_H, #$0D
.ps7g:
    jmp ProgramVoiceCommon

; ============================================================================
; Update60HzEffects
; ============================================================================
Update60HzEffects:
    mov a, !ZP_DUCK_TMR : beq .u_arp
    dec !ZP_DUCK_TMR : bne .u_arp
    mov a, #$00 : call SetDuckState

.u_arp:
    mov a, !ZP_ARP_ACT : beq .u_riser
    inc !ZP_ARP_STEP : mov a, !ZP_ARP_STEP : cmp a, #$03 : bcc .ua1 : mov !ZP_ARP_STEP, #$00
.ua1:
    mov a, !ZP_ARP_ROOT : mov x, !ZP_ARP_STEP : beq .uaw
    clrc : adc a, !ZP_ARP_ROOT+x
.uaw:
    mov y, !ZP_PATCH_OFF : cmp y, #$40 : bne .uawp
    call ComputeWave64PitchRaw : bra .uaww
.uawp:
    call ComputePulsePitchRaw
.uaww:
    mov $f2, #$22 : mov $f3, !ZP_PITCH_L : mov $f2, #$23 : mov $f3, !ZP_PITCH_H

.u_riser:
    mov a, !ZP_RISER_ACT : beq .u_dly
    mov a, !ZP_RISER_CLK : cmp a, #$1E : bcs .ur_v
    mov a, !ZP_SUBTICK : and a, #$01 : bne .ur_v
    inc !ZP_RISER_CLK : mov a, !ZP_RISER_CLK : call SetNoiseClock
.ur_v:
    mov a, !ZP_RISER_VOL : cmp a, #48 : bcs .u_dly
    clrc : adc a, #$01 : mov !ZP_RISER_VOL, a
    mov $f2, #$70 : mov $f3, a : mov $f2, #$71 : mov $f3, a

.u_dly:
    mov a, !ZP_L_DLY_TMR : beq .u_cut
    dec !ZP_L_DLY_TMR : bne .u_cut
    mov !ZP_CUR_ROW_L, !ZP_L_DLY_NOTE : mov !ZP_CUR_ROW_FX, #$00
    mov a, #$01 : call KoffPulse
    mov !ZP_KON, #$00 : call ProcessV0Lead
    mov a, !ZP_KON : and a, !ZP_VOICE_MASK : beq .u_cut
    call WriteKonA

.u_cut:
    mov a, !ZP_L_CUT_TMR : beq .u_ret
    dec !ZP_L_CUT_TMR : bne .u_ret
    mov !ZP_L_ACT, #$00 : mov a, #$01 : call KoffPulse

.u_ret:
    mov a, !ZP_L_RET_PER : beq .u_mod
    dec !ZP_L_RET_CNT : bne .u_mod
    mov !ZP_L_RET_CNT, !ZP_L_RET_PER
    mov a, !ZP_L_ACT : beq .u_mod
    mov a, #$01 : bbc !ZP_F0.5, .urt_g : mov a, #$03
.urt_g:
    and a, !ZP_VOICE_MASK : mov !ZP_TMP0, a
    call KoffPulse : mov a, !ZP_TMP0 : call WriteKonA

.u_mod:
    mov a, !ZP_L_ACT : bne .um_go : ret
.um_go:
    mov a, !ZP_L_AGE : cmp a, #$FF : beq .um_pwm : inc !ZP_L_AGE
.um_pwm:
    mov a, !ZP_PWM_EN : beq .um_sl
    ; Patch 2 ($20 = SAW_64) & Patch 4 ($40 = TRI_64) stay locked; Patch 3 ($30 = LSD) steps fast (div=2 -> 30 Hz!)
    mov a, !ZP_PATCH_OFF : cmp a, #$20 : beq .um_sl : cmp a, #$40 : beq .um_sl
    mov !ZP_TMP0, #$03 : cmp a, #$30 : bne .um_pd : dec !ZP_TMP0
.um_pd:
    inc !ZP_L_PWM_DIV : mov a, !ZP_L_PWM_DIV : cmp a, !ZP_TMP0 : bcc .um_sl
    mov !ZP_L_PWM_DIV, #$00
    mov a, !ZP_L_PWM_PH : inc a : and a, #$0F : mov !ZP_L_PWM_PH, a
    or a, !ZP_PATCH_OFF : mov x, a : mov a, !PWM_BANK+x : mov !ZP_L_SRCN, a : mov $f2, #$04 : mov $f3, a

.um_sl:
    mov a, !ZP_L_FX : and a, #$0F : asl a : asl a : asl a : mov !ZP_TMP0, a : mov !ZP_TMP1, #$00
    mov a, !ZP_L_FX : and a, #$F0
    cmp a, #$10 : beq .um_up
    cmp a, #$20 : beq .um_dn
    cmp a, #$30 : beq .um_po
    bra .um_vib
.um_up:
    movw ya, !ZP_L_CUR_L : addw ya, !ZP_TMP0 : movw !ZP_L_CUR_L, ya : bra .um_wr
.um_dn:
    movw ya, !ZP_L_CUR_L : subw ya, !ZP_TMP0 : bcs .um_dnok : mov a, #$00 : mov y, #$00
.um_dnok:
    movw !ZP_L_CUR_L, ya : bra .um_wr
.um_po:
    movw ya, !ZP_L_TGT_L : subw ya, !ZP_L_CUR_L : movw !ZP_TMP0, ya
    mov a, !ZP_TMP1 : asl a : ror !ZP_TMP1 : ror !ZP_TMP0
    mov a, !ZP_TMP1 : asl a : ror !ZP_TMP1 : ror !ZP_TMP0
    mov a, !ZP_TMP0 : or a, !ZP_TMP1 : beq .um_psnap
    movw ya, !ZP_L_CUR_L : addw ya, !ZP_TMP0 : movw !ZP_L_CUR_L, ya : bra .um_wr
.um_psnap:
    movw ya, !ZP_L_TGT_L : movw !ZP_L_CUR_L, ya
.um_wr:
    mov $f2, #$02 : mov $f3, !ZP_L_CUR_L : mov $f2, #$03 : mov $f3, !ZP_L_CUR_H : ret

.um_vib:
    mov a, !ZP_L_FX : and a, #$F0 : cmp a, #$40 : beq .um_vg
    mov a, !ZP_PATCH_OFF : cmp a, #$30 : beq .um_vg ; LSD Wormhole: immediate lush vibrato!
    mov a, !ZP_L_AGE : cmp a, #$05 : bcc .um_r
.um_vg:
    inc !ZP_L_VIB_PH : mov a, !ZP_L_VIB_PH : and a, #$0F : mov x, a
    mov a, !VIB_LUT+x : mov !ZP_TMP2, a : bpl .um_vp : eor a, #$FF : inc a
.um_vp:
    mov y, !ZP_L_CUR_H : mul ya : movw !ZP_TMP0, ya
    lsr !ZP_TMP1 : ror !ZP_TMP0 : lsr !ZP_TMP1 : ror !ZP_TMP0 : lsr !ZP_TMP1 : ror !ZP_TMP0
    movw ya, !ZP_L_CUR_L
    mov x, !ZP_TMP2 : bmi .um_vs
    addw ya, !ZP_TMP0 : bra .um_vw
.um_vs:
    subw ya, !ZP_TMP0
.um_vw:
    mov $f2, #$02 : mov $f3, a : mov $f2, #$03 : mov $f3, y
.um_r: ret

; ============================================================================
; Compact Shared DSP Helpers
; ============================================================================
SetDuckState:
    mov !ZP_DUCK_ACT, a
    mov a, !ZP_ARP_ACT : beq .sd_b
    mov a, !ZP_ARP_VOLL : call DuckShiftA : mov $f2, #$20 : mov $f3, a
    mov a, !ZP_ARP_VOLR : call DuckShiftA : mov $f2, #$21 : mov $f3, a
.sd_b:
    mov a, !ZP_B_ACT : beq .sd_r
    mov a, !ZP_B_VOL : call DuckShiftA : mov $f2, #$30 : mov $f3, a : mov $f2, #$31 : mov $f3, a
.sd_r: ret
DuckShiftA:
    ; Deep -8 dB punchy sidechain duck (3/8 = vol>>2 + vol>>3) when duck active!
    mov y, !ZP_DUCK_ACT : beq .dsr
    lsr a : lsr a : mov !ZP_TMP0, a : lsr a : clrc : adc a, !ZP_TMP0
.dsr: ret

SetMvolEcho:
    mov $f2, #$2C : mov $f3, a : mov $f2, #$3C : mov $f3, a
SetMvol:
    mov !ZP_MVOL, a : mov $f2, #$0C : mov $f3, a : mov $f2, #$1C : mov $f3, a : ret

PrepV6Noise:
    or !ZP_NON_MASK, #$40 : mov !ZP_VREG, #$60 : mov !ZP_SRCN, #!SRCN_PULSE_12 : ret

KoffPulse:
    mov $f2, #$5C : mov $f3, a : call WaitDspTwoSamples : mov $f2, #$5C : mov $f3, #$00 : ret

SetNoiseClock:
    and a, #$1F : mov !ZP_FLG_CACHE, a : mov $f2, #$6C : mov $f3, a : ret

WriteNon:
    mov $f2, #$3D : mov $f3, !ZP_NON_MASK : ret

WriteKonA:
    mov $f2, #$4C : mov $f3, a
    ; Zero-latency Kick latch (bit 4) + peak-latch 7 for any KON voice (catches 22 ms hats & blips!)
    mov !ZP_TMP2, a
    and a, #$10 : beq .wk_lp0 : mov !ZP_KICK_LATCH, #63
.wk_lp0:
    mov x, #$00
.wk_lp:
    lsr !ZP_TMP2 : bcc .wk_nx : mov a, #$07 : mov !ZP_VIZ_PK0+x, a
.wk_nx:
    inc x : cmp x, #$08 : bcc .wk_lp : ret

CheckArpRow:
    mov a, #$03 : bbc !ZP_F1.5, .car1 : mov a, #$01
.car1:
    and a, !ZP_ROW : ret

SetVoiceAdsr:
    mov $f2, y : mov $f3, a : inc y : mov $f2, y : mov $f3, x : ret

; LoadChordPtr: Resolve !ZP_CHORD_REF unit (0=A, 1=B, 2=OUTRO, 3=C) w/ auto-fallback -> CHORDS_A
LoadChordPtr:
    mov a, !ZP_CHORD_REF : xcn a : and a, #$03 : mov x, a
    mov a, !CHORD_VAL_L+x : and a, !UNIT_VALID_L : bne .lc_ok
    mov a, !CHORD_VAL_H+x : and a, !UNIT_VALID_H : bne .lc_ok
    mov x, #$00
.lc_ok:
    mov a, !CHORD_SLOT+x : mov x, a : jmp LoadUnitPtr

; ComputeLeadPitch: N=64 when !ZP_SRCN >= 8 (SAW/TRI/SINE/SLAP), N=32 for Pulse (0..7)!
ComputeLeadPitch:
    mov y, !ZP_SRCN : cmp y, #$08 : bcs ComputeWave64PitchRaw
ComputePulsePitchRaw:
    setc : sbc a, #12
ComputeWave64PitchRaw:
    cmp a, #24 : bcs .cw1 : mov a, #24
.cw1:
    cmp a, #96 : bcc .cw2 : mov a, #95
.cw2:
    setc : sbc a, #24 : asl a : mov x, a
    mov a, !SDSP_PITCH+x : mov !ZP_PITCH_L, a
    mov a, !SDSP_PITCH+1+x : mov !ZP_PITCH_H, a : ret

ProgOneShotMono:
    mov y, #$10
ProgMonoPitch:
    mov !ZP_VOLL, a : mov !ZP_VOLR, a : mov !ZP_PITCH_L, #$00 : mov !ZP_PITCH_H, y
    bra ProgramVoiceCommon
ProgramOneShot1000:
    mov !ZP_PITCH_L, #$00 : mov !ZP_PITCH_H, #$10
ProgramVoiceCommon:
    mov y, !ZP_VREG : mov x, #$00
.pvc_lp:
    mov a, !ZP_VOLL+x : mov $f2, y : mov $f3, a : inc y : inc x : cmp x, #$05 : bcc .pvc_lp
    mov a, !ZP_SRCN : asl a : mov x, a
    mov a, !ADSR_TBL+x   : mov $f2, y : mov $f3, a : inc y
    mov a, !ADSR_TBL+1+x : mov $f2, y : mov $f3, a : inc y
    mov $f2, y : mov $f3, #$00 : ret

WaitDspTwoSamples:
    mov y, #16
.wd: dbnz y, .wd : ret

; ============================================================================
; Compact Embedded Boot DSP Init Table (Static Driver Tables live @ $1A80!)
; ============================================================================
DspInitTbl:
    db $6C,$E0, $6C,$60, $5C,$FF, $4C,$00, $2D,$00, $3D,$00
    db $5D,$18, $6D,$D0, $7D,$06, $4D,$00, $FF
