; ============================================================================
; Minimal 150 BPM Stub SPC700 Driver (matching spc/SPC_ABI.md v1.0!)
; Used ONLY until @spc-sound lands spc/out/spc_driver.bin.
; Implements exact 400 Hz Timer-0 [7,7,6,7,7,6] = 100 ms/row 150 BPM clock,
; $2140-$2143 telemetry (ack_seq|row, bar, snare|kick_envx, lead_seq|pitch),
; and all CMD $01..$07 handshakes (including bulk/unit triplet reception)!
; ============================================================================
norom
arch spc700
org $000000
base $0200

!Z_ACK    = $00
!Z_ROW    = $01
!Z_BAR    = $02
!Z_PLAY   = $03
!Z_TIDX   = $04
!Z_TREM   = $05
!Z_KICK   = $06
!Z_SNARE  = $07
!Z_LSEQ   = $08
!Z_LPITCH = $09
!Z_PTR_L  = $0A
!Z_PTR_H  = $0B
!Z_CNT_L  = $0C
!Z_CNT_H  = $0D

Start:
    clrp
    mov x, #$EF : mov sp, x
    mov a, #$00
    mov !Z_ACK, a : mov !Z_ROW, a : mov !Z_BAR, a : mov !Z_PLAY, a
    mov !Z_TIDX, a : mov !Z_KICK, a : mov !Z_SNARE, a : mov !Z_LSEQ, a : mov !Z_LPITCH, a
    mov a, #7 : mov !Z_TREM, a

    ; Init S-DSP (unmute, FLG=$20 echo write off)
    mov $F2, #$6C : mov $F3, #$20
    mov $F2, #$0C : mov $F3, #$7F
    mov $F2, #$1C : mov $F3, #$7F
    mov $F2, #$5C : mov $F3, #$FF
    mov $F2, #$5C : mov $F3, #$00

    ; Start Timer 0 at 400 Hz ($FA = 20 -> 8000/20 = 400 Hz)
    mov $F1, #$00
    mov $FA, #20
    mov $F1, #$01

    ; Signal ready: zero ports $F4..$F7
    mov $F4, #$00 : mov $F5, #$00 : mov $F6, #$00 : mov $F7, #$00

MainLoop:
    ; 1. Poll Timer 0 ($FD)
    mov a, $FD
    bne .has_t
    jmp .chk_ipc
.has_t:
    mov y, a
.t_lp:
    mov a, !Z_PLAY
    beq .t_next
    dec !Z_TREM
    bne .t_next
    ; Advance sub-tick 0..5 -> durations [7,7,6,7,7,6]
    inc !Z_TIDX
    mov a, !Z_TIDX
    cmp a, #6 : bcc .t_no_row
    mov !Z_TIDX, #$00
    ; Advance row (0..15) and bar (1..38 -> $FF)
    inc !Z_ROW
    mov a, !Z_BAR
    cmp a, #38 : bne .norm_bar
    mov a, !Z_ROW : cmp a, #8 : bcc .row_ev
    mov !Z_BAR, #$FF : mov !Z_PLAY, #$00 : bra .row_ev
.norm_bar:
    mov a, !Z_ROW : cmp a, #16 : bcc .row_ev
    mov !Z_ROW, #$00
    inc !Z_BAR
.row_ev:
    ; Synthetic kick/snare/lead telemetry for visual sync testing!
    mov a, !Z_ROW : and a, #$03
    bne .no_k
    mov a, #$70 : mov !Z_KICK, a
.no_k:
    mov a, !Z_ROW : cmp a, #4 : beq .do_sn
    cmp a, #12 : bne .no_sn
.do_sn:
    mov a, #3 : mov !Z_SNARE, a
.no_sn:
    mov a, !Z_ROW : and a, #$01 : bne .t_reload
    inc !Z_LSEQ
    mov a, !Z_LSEQ : and a, #$03 : mov !Z_LSEQ, a
    mov a, !Z_ROW : asl a : adc a, #22 : and a, #$3F : mov !Z_LPITCH, a
.t_no_row:
    ; Decay kick & snare each tracker tick
    mov a, !Z_KICK : cmp a, #20 : bcc .k_z
    sbc a, #20 : bra .k_st
.k_z:
    mov a, #$00
.k_st:
    mov !Z_KICK, a
    mov a, !Z_SNARE : beq .t_reload
    dec !Z_SNARE
.t_reload:
    mov x, !Z_TIDX
    mov a, TickDurs+x
    mov !Z_TREM, a
.t_next:
    dbnz y, .t_lp
    call PublishPorts

.chk_ipc:
    mov a, $F4
    lsr a : lsr a : lsr a : lsr a
    cmp a, !Z_ACK
    bne .new_ipc
    jmp MainLoop
.new_ipc:
    ; New command! Save new ack_seq
    mov !Z_ACK, a
    mov a, $F4 : and a, #$0F
    cmp a, #$01 : beq .cmd_start
    cmp a, #$03 : beq .cmd_stop
    cmp a, #$05 : beq .cmd_unit
    cmp a, #$06 : beq .cmd_bulk
    ; CMD $02 BLIP, $04 FIR, $07 CTRL -> instant ack
    call PublishPorts
    jmp MainLoop

.cmd_start:
    mov a, $F5 : mov !Z_BAR, a
    mov a, #$00 : mov !Z_ROW, a : mov !Z_TIDX, a
    mov a, #7 : mov !Z_TREM, a
    mov a, #$01 : mov !Z_PLAY, a
    call PublishPorts
    jmp MainLoop

.cmd_stop:
    mov a, #$00 : mov !Z_PLAY, a
    call PublishPorts
    jmp MainLoop

.cmd_unit:
    mov a, $F5 : mov !Z_PTR_L, a
    mov a, $F6 : mov !Z_PTR_H, a
    mov a, $F7 : mov !Z_CNT_L, a
    mov !Z_CNT_H, #$00
    call PublishPorts
    bra .rx_triplets

.cmd_bulk:
    mov a, $F5 : mov !Z_PTR_L, a
    mov a, $F6 : mov !Z_PTR_H, a
    call PublishPorts
    ; Wait next packet with triplets_lo, triplets_hi
.wt_len:
    mov a, $F4 : lsr a : lsr a : lsr a : lsr a
    cmp a, !Z_ACK : beq .wt_len
    mov !Z_ACK, a
    mov a, $F5 : mov !Z_CNT_L, a
    mov a, $F6 : mov !Z_CNT_H, a
    call PublishPorts

.rx_triplets:
    mov a, !Z_CNT_L : or a, !Z_CNT_H : beq .rx_done
.rx_lp:
    mov a, $F4 : lsr a : lsr a : lsr a : lsr a
    cmp a, !Z_ACK : beq .rx_lp
    mov !Z_ACK, a
    mov y, #$00
    mov a, $F5 : mov (!Z_PTR_L)+y, a : inc y
    mov a, $F6 : mov (!Z_PTR_L)+y, a : inc y
    mov a, $F7 : mov (!Z_PTR_L)+y, a
    clrc : mov a, !Z_PTR_L : adc a, #$03 : mov !Z_PTR_L, a
    bcc .no_c : inc !Z_PTR_H
.no_c:
    call PublishPorts
    dec !Z_CNT_L
    mov a, !Z_CNT_L : cmp a, #$FF : bne .chk_rem
    dec !Z_CNT_H
.chk_rem:
    mov a, !Z_CNT_L : or a, !Z_CNT_H : bne .rx_lp
.rx_done:
    jmp MainLoop

PublishPorts:
    mov a, !Z_ACK : asl a : asl a : asl a : asl a
    or a, !Z_ROW : mov $F4, a
    mov a, !Z_BAR : mov $F5, a
    mov a, !Z_KICK : and a, #$7F
    mov x, !Z_SNARE : beq .pp_ns : or a, #$80
.pp_ns:
    mov $F6, a
    mov a, !Z_LSEQ : asl a : asl a : asl a : asl a : asl a : asl a
    or a, !Z_LPITCH : mov $F7, a
    ret

TickDurs:
    db 7, 7, 6, 7, 7, 6
