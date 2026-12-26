; ============================================================================
; WRONG DECADE — Standalone SPC700 Chiptracker bsnes Verification ROM (64 KB)
; ============================================================================
; Tests the exact 65C816 <-> SPC700 ABI (SPC_ABI.md):
;   1. Sony IPL upload of spc_driver.bin -> ARAM $0200
;   2. CMD_UPLOAD_BULK ($06) of spc_soundfont_pack.bin -> $1800 & order -> $1400
;   3. CMD_UPLOAD_UNIT ($05) of all pattern units -> $1000..$1391
;   4. CMD_SET_CTRL ($07) + CMD_START ($01) (configurable via TestCfg @ $00:8010)
;   5. Fires scale-pitched CMD_BLIP ($02) during Bar 1 decrunch
;   6. Logs (bar, row, kick_envx|snare, lead_seq|pitch) every VBlank -> WRAM $7E:4000!
; ============================================================================

asar 1.90
lorom
arch 65816

!IPC_SEQ        = $00
!IPL_CNT        = $01
!SRC_L          = $02
!SRC_H          = $03
!SRC_B          = $04
!LEN_L          = $06
!LEN_H          = $07
!VBL_CNT        = $08   ; uint16
!NMI_FLAG       = $0A
!LOG_IDX        = $0C   ; uint16 (byte offset into $7E:4000, max 4000 frames x 4 B = 16 KB)
!BLIP_IDX       = $0E
!CUR_P0         = $10
!CUR_P1         = $11
!CUR_P2         = $12
!CUR_P3         = $13
!UPLOAD_VBL     = $14   ; VBlanks spent uploading units (measures < 2 ms!)
!TMP0           = $16
!BASS_OUTRO_DN  = $18   ; 1 once BASS_OUTRO uploaded to $1084 at Bar 23!

; WRAM Telemetry Header ($7E:3FF0..$7E:3FFF) & Frame Log ($7E:4000..$7E:7FFF)
!LOG_HDR        = $7E3FF0
!LOG_BUF        = $7E4000

org $00FFC0
    db "WRONG DECADE SPC TEST"
    db $20, $00, $06, $00, $01, $33, $00
    dw $0000, $FFFF

org $00FFE4
    dw EmptyIrq, EmptyIrq, EmptyIrq, NmiHandler, EmptyIrq, EmptyIrq
org $00FFF4
    dw EmptyIrq, EmptyIrq, EmptyIrq, EmptyIrq, Reset, EmptyIrq

org $008000
EmptyIrq:
    rti

; ---- Patchable Test Configuration ($00:8010 — fixed ROM offset $0010!) ----
org $008010
TestCfg:
    db 1                      ; +0: START_BAR (1..38)
    db 1                      ; +1: PWM_EN (1=SRCN-swap PWM, 0=per-note duty)
    db $FF                    ; +2: VOICE_MASK ($FF=all, $01=Lead only for PWM test!)
    db 0                      ; +3: GLOBAL_TRANS (signed)
    db 1                      ; +4: SEND_DECRUNCH_BLIPS (1=yes on bar 1)
    db 0                      ; +5: reserved
    dw 0                      ; +6: reserved

org $008020
NmiHandler:
    php
    rep #$30
    pha : phx
    sep #$20
    lda $4210                 ; ack NMI
    inc !NMI_FLAG
    rep #$20
    inc !VBL_CNT
    plx : pla
    plp
    rti

Reset:
    sei
    clc : xce
    rep #$38
    ldx #$1FFF : txs
    lda #$0000 : tcd
    sep #$20
    lda #$00 : pha : plb

    lda #$80 : sta $2100      ; forced blank
    stz $4200 : stz $420B : stz $420C

    ; Clear DP $00..$3F
    ldx #$0000
.clr:
    stz $00,x : inx : cpx #$0040 : bne .clr

    ; Write magic signature "WDSPC01!" at $7E:3FF0 + snes_audio_runner WRAM anchor at $7E:3100
    ldx #$0000
.cp_sig:
    lda WramAnchorSig,x : sta $7E3100,x : inx : cpx #$0014 : bne .cp_sig
    lda #'W' : sta $7E3FF0
    lda #'D' : sta $7E3FF1
    lda #'S' : sta $7E3FF2
    lda #'P' : sta $7E3FF3
    lda #'C' : sta $7E3FF4
    lda #'0' : sta $7E3FF5
    lda #'1' : sta $7E3FF6
    lda #'!' : sta $7E3FF7

    ; 1. Boot upload SPC700 driver via Sony IPL -> ARAM $0200
    jsr BootUploadSpcDriver

    ; 2. Bulk upload soundfont pack ($1800) & default order list ($1400) via CMD $06
    rep #$20
    lda.w #SpcSoundfontPack : sta !SRC_L
    sep #$20 : lda.b #(SpcSoundfontPack>>16) : sta !SRC_B
    rep #$20
    lda.w #((SpcSoundfontPackEnd-SpcSoundfontPack)/3) : sta !LEN_L
    ldx #$1800
    jsr SpcUploadBulk

    rep #$20
    lda.w #SpcOrderDefault : sta !SRC_L
    sep #$20 : lda.b #(SpcOrderDefault>>16) : sta !SRC_B
    rep #$20
    lda.w #((SpcOrderDefaultEnd-SpcOrderDefault)/3) : sta !LEN_L
    ldx #$1620
    jsr SpcUploadBulk

    ; 3. Upload all pattern units via CMD_UPLOAD_UNIT ($05)!
    jsr UploadAllUnits

    ; 4. Apply TestCfg: CMD_SET_CTRL ($07) then CMD_START ($01)
    sep #$20
    lda TestCfg+3 : sta $2141 ; global_trans
    lda TestCfg+2 : sta $2142 ; voice_mask
    stz $2143
    lda #$07 : jsr SpcSendCmd

    lda TestCfg+0 : sta $2141 ; start_bar
    lda TestCfg+1 : sta $2142 ; pwm_en
    stz $2143
    lda #$01 : jsr SpcSendCmd

    ; Enable NMI and turn screen on (solid dark ink backdrop)
    stz $2121 : stz $2122 : stz $2122
    lda #$80 : sta $4200
    lda #$0F : sta $2100

    ; Record start VBL count at $7E:3FF8
    rep #$20
    stz !VBL_CNT
    stz !LOG_IDX
    stz !BLIP_IDX

MainLoop:
    sep #$20
.wait_nmi:
    lda !NMI_FLAG
    beq .wait_nmi
    stz !NMI_FLAG

    ; Double-read SPC700 ports $2140..$2143 (tear-free!)
.rd_spc:
    lda $2140 : sta !CUR_P0
    lda $2141 : sta !CUR_P1
    lda $2142 : sta !CUR_P2
    lda $2143 : sta !CUR_P3
    cmp $2143 : bne .rd_spc
    lda !CUR_P2 : cmp $2142 : bne .rd_spc
    lda !CUR_P1 : cmp $2141 : bne .rd_spc
    lda !CUR_P0 : cmp $2140 : bne .rd_spc

    ; Store 4-byte telemetry snapshot to $7E:4000 + LOG_IDX (up to 8,192 frames!)
    rep #$20
    lda !LOG_IDX
    cmp #$8000
    bcs .no_log
    tax
    sep #$20
    lda !CUR_P0 : sta $7E4000,x
    lda !CUR_P1 : sta $7E4001,x
    lda !CUR_P2 : sta $7E4002,x
    lda !CUR_P3 : sta $7E4003,x
    rep #$20
    txa : clc : adc #$0004 : sta !LOG_IDX
    sta $7E3FF8               ; live byte count of log
.no_log:
    sep #$20

    ; If SEND_DECRUNCH_BLIPS=1: Bar 1 decrunch blips (every 4 VBl, vol 84) + b27 r8..b28 live W4 chimes (every 8 VBl, vol 52)!
    lda TestCfg+4 : beq .no_blip
    lda !CUR_P1 : cmp #$01 : bne .chk_w4_blip
    lda !VBL_CNT : and #$03 : bne .no_blip
    lda #84 : sta $2142       ; crisp decrunch vol
    lda #$02 : sta $2143      ; 2-tick crisp blip
    bra .fire_blip
.chk_w4_blip:
    cmp #27 : bne .chk_b24_blip
    lda !CUR_P0 : and #$0F : cmp #$08 : bcc .no_blip
    bra .w4_blip_go
.chk_b24_blip:
    cmp #28 : bne .no_blip
.w4_blip_go:
    lda !VBL_CNT : and #$07 : bne .no_blip
    lda #52 : sta $2142       ; delicate echoing glass-bell chime during W4 proof!
    lda #$03 : sta $2143      ; 3-tick warm bell
.fire_blip:
    lda !BLIP_IDX : and #$0F : tax
    lda DecrunchBlipNotes,x
    sta $2141                 ; midi note
    lda #$02 : jsr SpcSendCmd
    inc !BLIP_IDX
.no_blip:
    ; If Bar 27 & BASS_OUTRO flag set in TestCfg+5 & not yet uploaded -> upload BASS_OUTRO to $1084!
    lda TestCfg+5 : beq .no_bo
    lda !BASS_OUTRO_DN : bne .no_bo
    lda !CUR_P1 : cmp #27 : bne .no_bo
    inc !BASS_OUTRO_DN
    rep #$20
    lda.w #(SongUnitsBlob+$03E8) : sta !SRC_L
    sep #$20
    lda.b #(SongUnitsBlob>>16) : sta !SRC_B
    ldx #$1084
    lda #22
    jsr SpcUploadUnit
.no_bo:
    jmp MainLoop

DecrunchBlipNotes:
    db 69, 72, 76, 79, 81, 76, 72, 74, 76, 79, 81, 84, 88, 84, 81, 76

WramAnchorSig:
    db "OVERWORLD", 0, "BOSS     ", 0

; ============================================================================
; SpcSendCmd: A = cmd (1..7), args already in $2141..$2143. Uses 4-bit ipc_seq!
; ============================================================================
SpcSendCmd:
    php : sep #$20
    sta !TMP0
    lda !IPC_SEQ : inc a : and #$0F : sta !IPC_SEQ
    asl a : asl a : asl a : asl a
    ora !TMP0
    sta $2140
.wait_ack:
    lda $2140
    lsr a : lsr a : lsr a : lsr a
    cmp !IPC_SEQ
    bne .wait_ack
    plp : rts

; ============================================================================
; SpcUploadBulk (CMD $06): X = ARAM dst, !SRC_L/H/B = src, !LEN_L/H = triplets
; ============================================================================
SpcUploadBulk:
    php : sep #$20
    stx $2141                 ; $2141=dst_lo, $2142=dst_hi (16-bit X store!)
    stz $2143
    lda #$06 : jsr SpcSendCmd

    ; Send 16-bit triplet count packet
    lda !LEN_L : sta $2141
    lda !LEN_H : sta $2142
    stz $2143
    lda #$00 : jsr SpcSendCmd

    jsr SendTripletLoop
    plp : rts

; ============================================================================
; SpcUploadUnit (CMD $05): X = ARAM dst, !SRC_L/H/B = src, A = n_triplets (<=85)
; ============================================================================
SpcUploadUnit:
    php : sep #$20
    sta !LEN_L : stz !LEN_H
    stx $2141                 ; $2141=dst_lo, $2142=dst_hi
    sta $2143                 ; $2143=n_triplets
    lda #$05 : jsr SpcSendCmd
    jsr SendTripletLoop
    plp : rts

SendTripletLoop:
    php : rep #$10 : sep #$20
    ldy #$0000
.lp:
    rep #$20
    lda !LEN_L : beq .done
    dec a : sta !LEN_L
    sep #$20
    lda [!SRC_L],y : sta $2141 : iny
    lda [!SRC_L],y : sta $2142 : iny
    lda [!SRC_L],y : sta $2143 : iny
    lda #$00 : jsr SpcSendCmd
    bra .lp
.done:
    plp : rts

; ============================================================================
; UploadAllUnits: Upload the 12 pattern slots from Bank $01 SongUnitsBlob
; ============================================================================
UploadAllUnits:
    php : rep #$10 : sep #$20
    ; Upload table: (aram_dst, rom_offset, n_triplets)
    ldy #$0000
.ul_lp:
    rep #$20
    lda UnitUploadManifest,y : beq .ul_done
    tax                       ; X = ARAM dst
    lda UnitUploadManifest+2,y : sta !SRC_L
    sep #$20
    lda.b #(SongUnitsBlob>>16) : sta !SRC_B
    lda UnitUploadManifest+4,y ; n_triplets
    phy
    jsr SpcUploadUnit
    ply
    iny : iny : iny : iny : iny : iny
    bra .ul_lp
.ul_done:
    plp : rts

UnitUploadManifest:
    dw $1000, SongUnitsBlob+$0000 : db 6, 0    ; CHORDS_A (18 B)
    dw $1012, SongUnitsBlob+$0012 : db 6, 0    ; CHORDS_B (18 B)
    dw $1040, SongUnitsBlob+$0040 : db 22, 0   ; BASS_A (66 B)
    dw $1084, SongUnitsBlob+$0084 : db 22, 0   ; BASS_B (66 B)
    dw $10C8, SongUnitsBlob+$00C8 : db 22, 0   ; DRUMS_A (66 B)
    dw $110C, SongUnitsBlob+$010C : db 22, 0   ; DRUMS_B (66 B)
    dw $1150, SongUnitsBlob+$0150 : db 6, 0    ; DRUMS_FILL (18 B)
    dw $1180, SongUnitsBlob+$0180 : db 43, 0   ; LEAD_A (129 B)
    dw $1204, SongUnitsBlob+$0204 : db 43, 0   ; LEAD_B (129 B)
    dw $1288, SongUnitsBlob+$0288 : db 43, 0   ; LEAD_AP (129 B)
    dw $130C, SongUnitsBlob+$030C : db 22, 0   ; COUNTER (66 B)
    dw $1350, SongUnitsBlob+$0350 : db 43, 0   ; OUTRO (4 bars, 129 B!)
    dw $13D4, SongUnitsBlob+$03D4 : db 6, 0    ; CHORDS_OUTRO (18 B!)
    dw $1540, SongUnitsBlob+$042C : db 6, 0    ; CHORDS_C (Act III 2029, 18 B!)
    dw $1554, SongUnitsBlob+$0440 : db 22, 0   ; BASS_C (Act III 2029, 66 B!)
    dw $1598, SongUnitsBlob+$0484 : db 43, 0   ; LEAD_C (Act III 2029, 129 B!)
    dw $0000

; ============================================================================
; BootUploadSpcDriver: Standard Sony IPL Boot ROM uploader -> ARAM $0200
; ============================================================================
BootUploadSpcDriver:
    php : rep #$30
.wait_bbaa:
    lda $2140 : cmp #$BBAA : bne .wait_bbaa

    ; Send spc_driver.bin -> $0200
    lda.w #SpcDriverBin : sta !SRC_L
    sep #$20 : lda.b #(SpcDriverBin>>16) : sta !SRC_B
    rep #$20 : lda.w #(SpcDriverBinEnd-SpcDriverBin) : sta !LEN_L
    ldx #$0200 : sep #$20 : lda #$CC
    jsr IplSendBlock

    ; Execute at $0200
    rep #$20 : lda #$0200 : sta $2142
    sep #$20 : stz $2141
    lda !IPL_CNT : clc : adc #$02 : bne .k_ok : inc a
.k_ok:
    sta $2140
.wait_exec:
    cmp $2140 : bne .wait_exec

    ; Zero ports so SPC700 enters MainLoop cleanly
    stz $2140 : stz $2141 : stz $2142 : stz $2143
.wait_ready:
    lda $2140 : bne .wait_ready
    stz !IPC_SEQ
    plp : rts

IplSendBlock:
    ; A = kick byte, X = ARAM dst, !SRC_L/H/B = src, !LEN_L/H = byte len
    php : rep #$10 : sep #$20
    pha
    stx $2142                 ; $2142=dst_lo, $2143=dst_hi
    lda #$01 : sta $2141      ; non-zero = transfer block
    pla
    sta $2140                 ; kick!
.w_k:
    cmp $2140 : bne .w_k
    stz !IPL_CNT
    ldy #$0000
.b_lp:
    lda [!SRC_L],y : sta $2141
    lda !IPL_CNT : sta $2140
.w_b:
    cmp $2140 : bne .w_b
    inc !IPL_CNT
    iny
    cpy !LEN_L
    bne .b_lp
    plp : rts

; ============================================================================
; Bank $01: Embedded SPC700 Driver, Soundfont Pack, Order List & Test Song Units
; ============================================================================
org $018000
SpcDriverBin:
    incbin "out/spc_driver.bin"
SpcDriverBinEnd:

SpcOrderDefault:
    incbin "out/spc_order_default.bin"
SpcOrderDefaultEnd:

SongUnitsBlob:
    incbin "out/test_song_units.bin"
SongUnitsBlobEnd:

SpcSoundfontPack:
    incbin "out/spc_soundfont_pack.bin"
SpcSoundfontPackEnd:
