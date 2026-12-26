; ============================================================================
; WRONG DECADE — 65C816 Direct Page, Telemetry, & WRAM Memory Map
; ============================================================================

; ---- Direct Page Scratch ($00..$0F) ----
!TMP0           = $00
!TMP1           = $02
!TMP2           = $04
!TMP3           = $06
!TMP4           = $08
!TMP5           = $0A
!NMI_FLAG       = $0C
!IRQ_FLAG       = $0E

; ---- Live Telemetry Block ($10..$3F — audited by capture_demo.py in bsnes!) ----
!TEL_VBLANKS    = $10   ; uint16 total 60 Hz VBlanks since demo start
!TEL_FRAMES     = $12   ; uint16 total 3DGS frames flipped to display
!TEL_LASTVBL    = $14   ; uint16 VBlanks for last 3DGS frame
!TEL_FPS        = $16   ; uint16 instantaneous integer FPS
!TEL_VISIBLE    = $18   ; uint16 visible projected splats last frame
!TEL_BAR        = $1A   ; uint16 live SPC700 bar (1..38, $FF=done)
!TEL_ROW        = $1C   ; uint16 live SPC700 row (0..15)
!TEL_ACT        = $1E   ; uint16 current demo act (0..5)
!TEL_SEED       = $20   ; uint16 active MinGRU seed
!TEL_ML_STEPS   = $22   ; uint16 total MinGRU GSU steps completed
!TEL_ML_VBL     = $24   ; uint16 total VBlanks spent in MinGRU GSU steps
!TEL_ML_LASTVBL = $26   ; uint16 VBlanks for last MinGRU step
!TEL_ML_TOKS    = $28   ; uint16 total emitted tokens stored in TOK_RING
!TEL_UNITS_SENT = $2A   ; uint16 bitmask of ARAM units uploaded to SPC700
!TEL_SCENE_ID   = $2C   ; uint16 active 3DGS scene ID (0..5)
!TEL_VFX_MODE   = $2E   ; uint16 active VFX mode (0..7)
!TEL_KALEIDO    = $30   ; uint16 1 iff Tilemap Kaleidoscope (Trick C) active
!TEL_GSU_BUSY   = $32   ; uint16 1 while GSU-2 is running
!TEL_GRID_VBL   = $34   ; uint16 active presentation grid (1, 3, 4, 6 VBlanks)
!TEL_SYNC_ERR   = $36   ; uint16 count of missed deadlines (target 0!)

; ---- SPC700 Live Sync & IPC State ($40..$57) ----
!IPC_SEQ        = $40   ; uint8 rolling 4-bit IPC sequence (0..15)
!IPL_CNT        = $42   ; uint8 IPL byte counter
!SPC_ROW        = $44   ; uint16 0..15
!SPC_BAR        = $46   ; uint16 0..38/$FF
!SPC_PREV_ROW   = $48   ; uint16 previous row (detect row edge)
!SPC_KICK_ENVX  = $4A   ; uint16 0..127 live V4ENVX
!SPC_PREV_KICK  = $4C   ; uint16 previous kick_envx (detect kick attack!)
!SPC_SNARE_HIT  = $4E   ; uint16 0 or 1
!SPC_PREV_SNARE = $50   ; uint16 previous snare_hit (detect snare attack!)
!SPC_LEAD_SEQ   = $52   ; uint16 0..3
!SPC_PREV_LSEQ  = $54   ; uint16 previous lead_seq (detect note-on!)
!SPC_LEAD_PITCH = $56   ; uint16 0..63 (MIDI-47)

; ---- Beat / Row Sub-Frame Counters ($58..$63) ----
!VBL_SUB        = $58   ; 0..5 VBlanks within current row
!BEAT_VBL       = $5A   ; 0..23 VBlanks within current beat
!ROW_TOTAL      = $5C   ; monotonic row counter (0..600)
!JOY_CUR        = $5E
!JOY_PREV       = $60
!JOY_NEW        = $62

; ---- Double-Buffered 2D Dirty-Rect & Frame-on-Grid DMA State ($64..$95) ----
!VR_BUF_IDX     = $64   ; 0=A ($0000), 1=B ($3000)
!PEND_BUF_IDX   = $66
!BUF_A_MINTX    = $68
!BUF_A_MAXTX    = $6A
!BUF_B_MINTX    = $6C
!BUF_B_MAXTX    = $6E
!BUF_A_MINTY    = $70
!BUF_A_MAXTY    = $72
!BUF_B_MINTY    = $74
!BUF_B_MAXTY    = $76
!DMA_MINTX      = $78
!DMA_NCOLS      = $7A
!DMA_MINTY      = $7C
!DMA_NROWS      = $7E
!DMA_COL_B      = $80
!DMA_TILES      = $82
!DMA_WRAM_PTR   = $84
!DMA_VRAM_ROW   = $86
!DMA_COL_CUR    = $88
!DMA_COL_REM    = $8A
!DMA_C1         = $8C   ; remaining cols to DMA in NMI/IRQ
!DMA_PENDING    = $8E   ; 1 = staged in WRAM $7F ready to arm
!DMA_ACTIVE     = $90   ; 1 = currently streaming WRAM $7F -> VRAM
!FLIP_READY     = $92   ; 1 = DMA done, awaiting Grid VBlank flip!
!WANT_KALEIDO   = $94   ; 0 = window ($28), 1 = kaleidoscope ($2C)

; ---- Freeze-Beat VRAM Tile Swap State ($96..$9F) ----
!SWAP_ACTIVE    = $96   ; 1 = NMI streams SWAP_SRC -> SWAP_VRAM_DST (up to 4KB/VBl)
!SWAP_SRC       = $98   ; WRAM $7E offset (starts at !VRAM_SWAP_BUF = $6000)
!SWAP_VRAM_DST  = $9A   ; VRAM word address
!SWAP_BYTES_REM = $9C   ; remaining bytes to DMA
!FROZEN_BG1     = $9E   ; 1 = freeze BG1 framebuffer (bars 11 & 23)

; ---- 60 Hz Visual / Trick A / B / C / HDMA / OAM State ($A0..$FF) ----
!HDMA_MASK      = $A0   ; bitmask written to $420C in NMI (Ch 1..7)
!BG0_MODE       = $A2   ; 0=ink, 1=WritingBars, 2=Sky, 3=CopperBars, 4=WritingBarsCollapse
!BG2_MODE       = $A4   ; 0=off, 1=Logo, 2=Stars, 3=AxelayGrid, 4=Blueprint, 5=WarpStreaks
!BG1_FX_MODE    = $A6   ; 0=static, 1=SineMelt, 2=WhipSmear, 3=BeatPunch
!MASTER_BRIGHT  = $A8   ; 0..15 for INIDISP letterbox
!FLASH_LEVEL    = $AA   ; 0..31 white fixed-color drop flash (decays -5/frame)
!MOSAIC_LVL     = $AC   ; 0..15 ($2106 = (lvl<<4)|$01 for BG1 mosaic)
!SHADER_EN      = $AE   ; 1 = 60 Hz Trick B CGRAM Deferred Shader active!
!SHADER_AZ      = $B0   ; 0..31 key light azimuth (snaps on kick!)
!SHADER_SPEC    = $B2   ; 0..3 snare specular flash countdown
!PAL_UPLOAD_REQ = $B4   ; 1 = DMA full 512 B CGRAM_STAGE -> CGRAM in NMI
!BG1_PAL_REQ    = $B6   ; 1 = DMA 320 B CGRAM_BG1_SHADED -> CGRAM 32..191
!H_DIRTY        = $B8   ; 1 = rebuild Writing Bars from H_SHADOW
!H_FLASH_TMR    = $BA   ; 0..2 frames newest token band flashes white!
!H_SCROLL       = $BC   ; creeps up 1 line/frame during Writing Bars
!H_COLLAPSE     = $BE   ; 0..96 collapse amount during Act 0 Fission
!BG1_SCR_X      = $C0   ; 60 Hz BG1HOFS timewarp (whip-pan / punch)
!BG1_SCR_Y      = $C2   ; 60 Hz BG1VOFS timewarp (Act II bunny hop arc!)
!BG2_SCR_Y      = $C4   ; 60 Hz BG2VOFS (logo slam-in / exit / grid sink)
!YAW_VEL        = $C6   ; signed camera yaw velocity (for Axelay banking!)
!SKY_KICK_BOOST = $C8   ; 0..4 copper horizon kick brighten
!LASER_EN       = $CA   ; 1 = Act III bar 22 full-screen 256 px MRI laser + x-ray!
!LASER_SY       = $CC   ; 60 Hz interpolated screen Y (48..175) of MRI scanline
!LASER_TARGET_Y = $CE   ; latest GSU V_CUT_SY + 48
!CRT_PHASE      = $D0   ; 0=off, 1..96 vertical collapse, 97..192 horiz window dot!
!ODOM_EN        = $D2   ; 0=off, 1=show 4 digits, 2=slot-machine spin!
!CAPTION_ID     = $D4   ; 0=off, 1="WRITING BARS 01-11", 2="WRITING BARS 12-19", 3="WRITING BARS 24-37"
!SCROLL_EN      = $D6   ; 1 = Act V 16x16 sine greets scroller!
!SHADOW_EN      = $D8   ; 1 = Act II subtractive bunny shadow!
!SPARK_MODE     = $DA   ; 0=off, 1=spout (anc0), 2=ears (anc0+anc1), 3=4-way kaleido!
!ANCHOR0_SX     = $DC   ; screen X (48 + GSU sx)
!ANCHOR0_SY     = $DE   ; screen Y (48 + GSU sy)
!ANCHOR1_SX     = $E0
!ANCHOR1_SY     = $E2
!OAM_IDX        = $E4
!OAM_HI_IDX     = $E6
!NMI_T0         = $E8
!NMI_T1         = $EA
!NMI_T2         = $EC
!NMI_T3         = $EE
!MELT_AMP       = $F0   ; 0..10 px sine melt amplitude (Freeze #1 & #2)
!COMP_WIN       = $F2   ; active composition window (1..4, 0=none)
!COMP_DONE_MASK = $F4   ; bitmask of completed windows (bit0=W1..bit3=W4)
!LAST_SCENE_SW  = $F6   ; last bar/event marker for one-shot triggers
!PREV_VBL       = $F8   ; VBlank snapshot for FPS calc
!IPL_SRC_L      = $FA   ; 24-bit pointer for boot IPL / ROM copy
!IPL_SRC_B      = $FC
!IPL_LEN        = $FE

; ---- WRAM Bank $7E Buffers ($7E:2000..$7E:8FFF — 100% RON=1 safe!) ----
!OAM_BUF           = $2000  ; 512 B low OAM ($2000..$21FF)
!OAM_HI            = $2200  ; 32 B high OAM ($2200..$221F)
!SPARKS_RAM        = $2220  ; 24 x 8 B = 192 B ($2220..$22DF): [life, x_q8, y_q8, vx_vy]
!ODOM_STATE        = $22E0  ; 16 B: 4 digits (d0..d3) + 4 roll offsets (0..31)
!SCROLL_STATE      = $22F0  ; 16 B: scroll_x_q4, char_idx, phase
!SCROLL_TEXT       = $2300  ; 160 B: greets string mapped to font16 glyph IDs!
!CAP_STR_BUF       = $2800  ; 312 B ($2800..$2937): 13 x 24 B centered font8 tile IDs for v4 labels!
!EQ_RAW            = $2940  ; 8 B: live raw S-DSP 8-ch ENVX levels (0..15)
!EQ_DISP           = $2948  ; 8 B: ballistic displayed EQ heights (0..15)
!EQ_PEAK           = $2950  ; 8 B: peak-hold bar heights (0..15)
!EQ_HOLD           = $2958  ; 8 B: peak-hold countdown timers (0..18 VBl)
!H_ACT             = $2960  ; 64 B: v12.3 dynamic neural-delta activity |h1-h1_prev|*2 + (|h1|>>2) for Writing Bars!
!DEFER_PAL_BUF     = $29A0  ; 320 B ($29A0..$2ADF): v12.7 GSU-flip-synchronized BG1 palette staging (CGRAM 32..191)!
!BG2_BASE_PAL      = $2AE0  ; 32 B ($2AE0..$2AFF): v12.9 Clean base BG2 Pal 0 snapshot for 60 Hz Pouet CGRAM modulation!

!CGRAM_STAGE       = $2400  ; 512 B full CGRAM snapshot ($2400..$25FF)
!CGRAM_BG1_SHADED  = $2600  ; 320 B Trick B 60 Hz shaded BG1 CGRAM 32..191 ($2600..$273F)
!H_SHADOW          = $2740  ; 64 B copy of MinGRU h[1][0..63] ($2740..$277F)
!H_FLASH_IDX       = $2780  ; uint16 band index (0..63) flashing white
!HDMA_BACK_BANK    = $279A  ; uint8 ($7E or $7F) inactive HDMA build bank!
!HDMA_DESC         = $27A0  ; 56 B (7 x 8 B): staged Ch 1..7 HDMA regs [dmap,bbad,a1l,a1h,a1b]
!CHORDS_A_TOK      = $27E0  ; 4 B sampled CHORDS_A tokens
!CHORDS_B_TOK      = $27E4  ; 4 B sampled CHORDS_B tokens
!ARP_TOK           = $27E8  ; 2 B sampled ARP_CFG tokens
!DRUM_FILL_TOK     = $27EC  ; 4 B sampled DRUM_FILL tokens
!CHORDS_C_TOK      = $27F0  ; 4 B sampled CHORDS_C tokens (v7 W3B 2029 T-800!)

; Low-WRAM Scene/Camera Vars ($00:1F40..$00:1F5F — mirrored in $7E, fast 16-bit abs!)
!CAM_YAW           = $1F40
!CAM_PITCH         = $1F42
!CAM_DIST          = $1F44
!ACT_VFX_PH        = $1F46
!ACT_VFX_AMP       = $1F48
!ACT_RAD_SCALE     = $1F4A
!ACT_POS_SCALE     = $1F4C
!ACT_CUT_Y         = $1F4E
!ACT_FLAGS         = $1F50
!ACT_RMODE         = $1F52
!ACT_NSPLATS       = $1F54
!ACT_SINGLE_R      = $1F56
!ACT_ANC_EN        = $1F58
!EQ_EN             = $1F5A  ; Legacy (kept 0 in v5)
!HUD_EN            = $1F5C  ; 0=off, 1=T-800 HUD corner brackets + eye lock-on reticles!
!VIS_MODE          = $1F5E  ; bit0=Bot32Eq(y=184), bit1=ActV32Eq(y=152), bit2=Scope96x16(y=16), bit3=LiveTracker(2r), bit4=FreezeTracker(3r)
!WINAMP_VRAM_DST   = $1F60  ; BG2 tilemap VRAM word addr ($5AE0 rows 23..25, $5A60 rows 19..21)
!SCOPE_DMA_REQ     = $1F62  ; 1 = DMA 768 B !OSC_TILES -> VRAM $7E80 in NMI
!EQ_MAP_DMA_REQ    = $1F64  ; 1 = DMA 192 B !WINAMP_MAP -> VRAM !WINAMP_VRAM_DST in NMI
!VIS_BG2_PAL       = $1F66  ; 0=logo_pal, 1=winamp_pal active on BG2 Pal 1
!TRK_PREV_ROW      = $1F68  ; last SPC_ROW recorded to ProTracker tape

; ---- v7 Multi-Decade Composer State (low WRAM $1F34..$1F3F, shared by composer.asm + MainLoop) ----
!CS_PR_BUF         = $1F34  ; uint16 Piano Roll target buffer for StepMelodyBar notes ($FFFF = none)
!CS_UNIT_LOG       = $1F36  ; uint16 SRAM write ptr into !UNIT_LOG ARAM-unit audit log
!CS_W3B_VBL        = $1F38  ; uint16 last TEL_VBLANKS a paced W3B step ran (Act II slack composition)
!CS_W4_VBL         = $1F3A  ; uint16 last TEL_VBLANKS a paced W4 Live Proof step ran (1 step / 2 VBl!)
!CS_W3_VBL         = $1F3C  ; uint16 last TEL_VBLANKS a paced W3 silent slack step ran (Act I b3..b8!)
!WIN_W3B           = 5      ; window id for W3B (done-bit $10)
!COMP_ALL_DONE     = $001F  ; W1=1, W2=2, W3=4, W4=8, W3B=$10
!ACT_SCENE_B       = $1F6A  ; Scene B ID for Morph / v6 LSD Warp-Morph!
!LSD_PAL_T         = $1F6C  ; 0..4 smooth Chrome->Acid (or v9 Flat2D->Chrome) crossfade level!
!PERSP_K           = $1F6E  ; v9 Optical Dolly Zoom Q1.14 perspective factor ($4000=1.00x default!)
!PEND_LASER_Y      = $1F70  ; v11: GSU-projected V_CUT_SY+48
!HIDE_BG1_FLIP     = $1F72  ; v12.1: 1 = hide stale BG1 in $212C until new scene's first frame flips in .do_flip!
!BOOKEND_SPARK     = $1F74  ; v11: 1 = razor-sharp OAM phosphor star-spark (tile 253 @ 124,108)!
!QUENCH_VBL        = $1F76  ; v12.7: Pure monotonic 60 Hz VBlank counter (0..150) driving Cryo-Laser + V_CUT_Y!
!DEFER_PAL_FLIP    = $1F78  ; v12.7: Countdown (0=off, 1=commit on next .do_flip, 2=skip 1 stale flip then commit!)
!DEFER_PAL_SYNC    = $1F7A  ; v12.7: 1 = copy !DEFER_PAL_BUF -> !CGRAM_STAGE+64 AFTER forced blank exits (zero VBlank overrun!)
!DEFER_PAL_ARM     = $1F7C  ; v12.7: 1 = arm !DEFER_PAL_FLIP inside StageDirtyRectToWram for THIS exact new GSU frame!
!BG2_PAL_REQ       = $1F7E  ; v12.9: 1 = DMA 30 B !CGRAM_STAGE+2 -> CGRAM 1..15 in NMI (BG2 Pouet CGRAM pulse!)

; ---- v5 Winamp 32-Band Spectrum + 96x16 Connected-Pixel Oscilloscope + ProTracker ($7E:A000..$7E:C5FF, RON=1 safe!) ----
!V5_CODE_BASE      = $A000  ; Jump table: $A000=Spectrum, $A004=Scope, $A008=TrackerOam, $A00C=RecordRow, $A010=RecordMlTok
!WINAMP_RAW        = $C000  ; 32 B: raw target heights (0..24)
!WINAMP_H          = $C020  ; 32 B: ballistic displayed heights (0..24)
!WINAMP_PK         = $C040  ; 32 B: floating peak-hold heights (0..24)
!WINAMP_HOLD       = $C060  ; 32 B: peak-hold timers (0..14)
!WINAMP_MAP        = $C080  ; 192 B: 3 rows x 32 cols x u16 BG2 tilemap ($C080..$C13F)
!TRK_HIST          = $C140  ; 48 B: 3 rows x 16 B oam_font8 tile IDs ($C140..$C16F)
!OSC_PREV_Y        = $C170  ; uint16 prev y for connected-pixel trace
!OSC_S0            = $C172  ; scratch 0 (phase1)
!OSC_S1            = $C174  ; scratch 1 (phase2)
!OSC_S2            = $C176  ; scratch 2 (freq1)
!OSC_S3            = $C178  ; scratch 3 (amp_mode)
!OSC_S4            = $C17A  ; scratch 4 (tx*32)
!OSC_S5            = $C17C  ; scratch 5 (px 0..7)
!OSC_S6            = $C17E  ; scratch 6 (y_lo/y_hi)
!OSC_TILES         = $C200  ; 768 B: 22 x 32 B 4bpp dynamic scope tiles ($C200..$C4BF -> VRAM $7E80..$7FDF!)
!PR_BUF_W1         = $C500  ; 128 B: 32 x 4B [pos64, y_off, dur_tile, dur_rows] for W1 Decrunch live gen
!PR_BUF_LEADA      = $C580  ; 128 B: 32 x 4B REAL MinGRU LEAD_A notes (W2 -> Act I b7..10!)
!PR_BUF_LEADB      = $C600  ; 128 B: 32 x 4B REAL MinGRU LEAD_B notes (W3 b11 -> Act II b12..17 & Act III b18..22!)
!PR_BUF_LEDAP      = $C680  ; 128 B: 32 x 4B REAL MinGRU LEAD_LSD notes (v7 W4 b23 -> Act IV b24..27!)
!PR_BUF_LEADC      = $C700  ; 128 B: 32 x 4B REAL MinGRU LEAD_C notes (v7 W3B b12..16 -> Act III b18..22!)
!PR_NBUF           = 5      ; buffers: 0=W1/OUTRO, 1=LEAD_A, 2=LEAD_B, 3=LEAD_LSD, 4=LEAD_C
!PR_COUNTS         = $C780  ; 10 B (5 x u16): note counts [W1/OUTRO, LEADA, LEADB, LSD, LEADC] (max 32 each!)
!PR_GEN_CUR        = $C78A  ; uint16 live generation write-head pos64 (0..63)
!PR_GEN_BUF        = $C78C  ; uint16 active generation buffer index (0..4)
!PR_TARG_BUF       = $C78E  ; uint16 target buffer index passed to V5AppendPianoNote
!PR_ARG_POS        = $C790  ; uint16 pos64 arg
!PR_ARG_PITCH      = $C792  ; uint16 pitch_tok arg
!PR_ARG_DUR        = $C794  ; uint16 eff_dur arg
!PR_T0             = $C796  ; MainLoop-only scratch (NEVER touched by NMI!)
!PR_T1             = $C798
!PR_T2             = $C79A
!PR_T3             = $C79C
!ML_VIS_BARS       = $C7B0  ; 32 B ($C7B0..$C7CF): live MinGRU next-token softmax weights for b23.8..b25.7!
!LSD_PAL_WRAM      = $C800  ; 320 B ($C800..$C93F): kaleido_pal.bin for 60 Hz Chrome->Acid crossfade!

; ---- Double-Buffered HDMA Tables ($8000..$90FF in BOTH Bank $7E and Bank $7F!) ----
; NMI latches Front Bank into $4310..$4374 BEFORE $420C; builder writes Back Bank!
!HDMA_BG0          = $8000  ; 1,024 B: Ch 2 CGRAM 0 backdrop (Writing Bars / Sky / Copper Bars)
!HDMA_CGR_A        = $8400  ; 384 B: Ch 3 CGRAM addr+c0 (Logo 17 + Act V Scroller 227)
!HDMA_CGR_B        = $8580  ; 256 B: Ch 5 CGRAM c1 (Logo 18 + Scroller 228)
!HDMA_CGR_C        = $8680  ; 256 B: Ch 6 CGRAM c2 (Logo 19 + Scroller 229)
!HDMA_CGR_D        = $8780  ; 256 B: Ch 7 CGRAM c3 (Logo 20 + Scroller 230)
!HDMA_BG2VOFS      = $8880  ; 512 B: Ch 3 BG2VOFS (Axelay Trench / CRT squeeze)
!HDMA_BG2HOFS      = $8A80  ; 512 B: Ch 4 BG2HOFS (Logo wave / Stars / Axelay banking / Warp)
!HDMA_BG1HOFS      = $8C80  ; 512 B: Ch 5 BG1HOFS (Sine Melt / Whip Smear / Punch)
!HDMA_COLDATA      = $8E80  ; 256 B: Ch 6 COLDATA (MRI Laser Scanline)
!HDMA_CGADSUB      = $8F80  ; 256 B: Ch 7 CGADSUB (MRI Laser Add+Sub / Act II Shadow!)
!HDMA_INIDISP      = $9080  ; 128 B: Ch 1 INIDISP (Letterbox 16..207 + CRT-Off collapse)

; ---- Static WRAM LUT Mirrors ($7E:4000..$7E:5FFF — 100% RON=1 safe!) ----
!SIN256_WRAM       = $4000  ; 256 B sine256.bin
!MINT_RAMP_WRAM    = $4100  ; 128 B hdma_mint_ramp.bin (64 x u16)
!SKY_ACT_WRAM      = $4180  ; 384 B active act 192 x u16 sky gradient
!LOGO_COP_WRAM     = $4300  ; 512 B hdma_logo_copper.bin (64 x 4 x u16)
!COP_BARS_WRAM     = $5900  ; up to 256 B hdma_copper_bars.bin (3 or 6 rainbow bars x 12 x u16!)
!SPEC_BINS_WRAM    = $4550  ; 64 B  gbuf_spec_bins.bin (32 x 2 B)
!TRENCH_SKEW_WRAM  = $4590  ; 136 B trench_skew_q88.bin (68 x i16)
!SHADE_LUT_WRAM    = $4620  ; 512 B shade_lut.bin (32 x 16 B)
!ENV_CHROME_WRAM   = $4820  ; 1,024 B env_<sky>.bin (32 x 16 x u16)
!ENV_GOLD_WRAM     = $4C20  ; 1,024 B env_gold_<sky>.bin (32 x 16 x u16)
!TRENCH_VOFS_WRAM  = $5020  ; 1,088 B hdma_trench_vofs.bin (8 x 68 x u16)
!RAMPS_WRAM        = $5460  ; 640 B <scene>_ramps.bin (10 x 32 x u16)
!ALBEDO_KIND_WRAM  = $56E0  ; 16 B  <scene>_albedo_kind.bin
!SCR_GRAD_WRAM     = $5700  ; 448 B hdma_scroller_grad.bin (32 x 7 x u16)
!BP_PAL_LIT_WRAM   = $58C0  ; 32 B  bg2_blueprint_pal.bin
!BP_PAL_DIM_WRAM   = $58E0  ; 32 B  bg2_blueprint_pal_dim.bin
!VRAM_SWAP_BUF     = $6000  ; 8,192 B ($6000..$7FFF) Freeze-Beat BG2/OBJ tile staging!

; ---- Scene IDs ----
!SC_TEAPOT         = 0
!SC_BUNNY          = 1
!SC_DRAGON1024     = 2
!SC_DRAGON768      = 3
!SC_DIGITS         = 4
!SC_FAMILY         = 5
!SC_ENDO1024       = 6
!SC_ENDO768        = 7
!SC_OHSHIT         = 8      ; v8: Real 3DGS sculpted stacked "OH / SHIT" (ohshit_768.bin)!
!SC_DIGITS_1993    = 9      ; v12.3: 512-splat Hungarian-matched silver chrome "1993" (CGRAM 32..111)
!SC_DIGITS_2026    = 10     ; v12.3: 512-splat Hungarian-matched molten gold "2026" (CGRAM 112..191)
