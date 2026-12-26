; ============================================================================
; WRONG DECADE — SuperFX GSU-2 Shared SRAM & ROM Map Definitions
; Locked 100% to ASSET_ABI.md v1, ml/SPEC.md v1.0, and spc/SPC_ABI.md v1.0!
; ============================================================================
; Cart SRAM ($70:0000..$70:FFFF, 64 KB, RAMBR = $00):
;   $0000..$01FF : GSU Fast Variables & Scratch (3DGS mailbox + MinGRU fast scratch)
;   $0200..$03FF : 256 Z-sort bucket heads (BUCKET_HEAD[0..255] u16)
;   $0400..$53FF : 20 KB 8bpp Column-Major Framebuffer (160x128; Kaleidoscope uses 128x96)
;   $5400..$93FF : Projected Splat Arena (up to 2,048 x 8B)
;   $9400..$C3FF : VFX Geometry Buffer (up to 1,024 x 12B)
;   $C400..$EAFF : Free SRAM Headroom
;   $EB00..$EDFF : REMAP_SRAM (768 B cached MORPH_REMAP if needed)
;   $EE00..$EEFF : NORM_BIN_SRAM (256 B gbuf_nbin_lut.bin from ASSET_ABI.md §1.2)
;   $F000..$F1FF : SIN_LUT_SRAM (256 x i16)
;   $F400..$F5FF : INV_Z_SRAM (256 x i16)
;   $F600..$FFFF : MinGRU Exclusive Region (exact ml/SPEC.md §3.1-3.2 layout!)
; ============================================================================

; ---- 3DGS Mailbox & Camera Vars ($0000..$00CF, even addresses for LMS/SMS) ----
!V_GSU_CMD    = $0000    ; 0=3DGS Render, 1=MinGRU Dispatch (reads M_CMD at $F680!)
!V_YAW        = $0002    ; 0..255
!V_PITCH      = $0004    ; signed -64..+64 (masked &255)
!V_CAMDIST    = $0006    ; e.g. 20480 (2.5 in Q3.13 -> cam_dist=20480 or 16384; matched to SPEC v1)
!V_NSPLATS    = $0008    ; active prefix splat count (1..1024; fission uses 2,4,8..1024!)
!V_SPLOFF     = $000A    ; Scene A byte offset inside V_SPLBANK
!V_SPLBANK    = $000C    ; Scene A GSU linear ROM bank ($43 or $44)
!V_VISCNT     = $000E    ; OUT: visible projected splat count

!V_R00        = $0010    ; 3x3 Camera Rotation Matrix (Q0.15)
!V_R01        = $0012    ; (0 for Rx(pitch)*Ry(yaw))
!V_R02        = $0014
!V_R10        = $0016
!V_R11        = $0018
!V_R12        = $001A
!V_R20        = $001C
!V_R21        = $001E
!V_R22        = $0020
!V_CAM_REL    = $0022    ; cam_dist - 8192

!V_COL_OP     = $0024
!V_SPLAT_IDX  = $0026
!V_PROJ_PTR   = $0028
!V_ZIDX       = $002A
!V_BUCKET     = $002C
!V_NEXT       = $002E
!V_SPAN_W     = $0030
!V_RMODE      = $0032    ; 0 = Full Gaussian Blend, 1 = 2x2 Point Cloud
!V_FLAGS      = $0034    ; bit0=G-buffer mode, bit1=BackfaceCull(sz<1024), bit2=Kaleidoscope 128x96, bit3=RadScale Q8.8, bit4=RadOverride
!V_RAD_SCALE  = $0036    ; Q8.8 radius multiplier ($0100=1.0x, $0120=+12% kick breath, fission_infl_q88) OR abs radius_q13 when bit4=1!
!V_POS_SCALE  = $0038    ; Q0.15 position scale for Act V implode ($7FFF=1.0, 0=point)
!V_VIEW_W     = $003A    ; 160 (normal) or 128 (kaleidoscope)
!V_VIEW_H     = $003C    ; 128 (normal) or 96 (kaleidoscope)
!V_CX         = $003E    ; 80 (normal) or 127 (kaleidoscope inner corner)
!V_CY         = $0040    ; 64 (normal) or 95 (kaleidoscope inner corner)
!V_CULL_T     = $0042    ; Backface cull threshold (+1024 per ASSET_ABI.md §1.2)

; ---- 3D Anchor & MRI Cut-Plane I/O ($0044..$006F) ----
!V_ANCHOR_EN  = $0044    ; bit0=anchor 0, bit1=anchor 1, bit2=MRI cut Y
!V_ANC0_X     = $0046    ; IN: Anchor 0 3D coords (Teapot spout / Bunny L-ear)
!V_ANC0_Y     = $0048
!V_ANC0_Z     = $004A
!V_ANC1_X     = $004C    ; IN: Anchor 1 3D coords (Bunny R-ear)
!V_ANC1_Y     = $004E
!V_ANC1_Z     = $0050
!V_ANC0_SX    = $0052    ; OUT: projected screen X in 0..159 (or $FFFF if culled)
!V_ANC0_SY    = $0054    ; OUT: projected screen Y in 0..127
!V_ANC1_SX    = $0056    ; OUT: projected screen X in 0..159
!V_ANC1_SY    = $0058    ; OUT: projected screen Y in 0..127
!V_CUT_Y      = $005A    ; IN: MRI slice plane world Y (+12000 -> -12000)
!V_CUT_SY     = $005C    ; OUT: MRI slice plane projected screen Y (0..127 inside 3D window)
!V_SINGLE_R   = $005E    ; IN: Single-splat pixel radius (1..15)
!V_SINGLE_COL = $0060    ; IN: Single-splat color index (e.g. 190 = pure white)

; ---- VFX Parameters & Scratch ($0070..$008E) ----
!V_VFX_MODE   = $0070    ; 0=Std/GBuf/Cull, 1=Relight(RAMP), 2=Twist, 3=Wobble, 4=Shatter, 5=InvSlice, 6=Morph, 7=Single/Implode
!V_VFX_PHASE  = $0072    ; 0..255 phase
!V_VFX_AMP    = $0074    ; live VFX amplitude (twist_amp, wobble_amp, shatter_env)
!V_SCENE_IDX  = $0076    ; active scene index (0..5)
!V_NSPLATS_B  = $0078    ; Scene B splat count (MORPH)
!V_SPLOFF_B   = $007A    ; Scene B offset (MORPH)
!V_SPLBANK_B  = $007C    ; Scene B bank (MORPH)
!V_VFX_NACT   = $007E    ; active splat count in !VFX_BUF
!V_VFX_PTR    = $0080
!V_FX_P0      = $0082
!V_FX_P1      = $0084
!V_FX_P2      = $0086
!V_FX_P3      = $0088
!V_FX_P4      = $008A
!V_SPLCUR     = $008C
!V_SPLCUR_B   = $008E

; ---- Dirty Bounds & Rasterizer Speed State ($0090..$00BE) ----
!V_INVZ_RDY   = $0090    ; 1 once INV_Z / SIN_LUT / NORM_BIN copied into SRAM
!V_MIN_Z      = $0092
!V_MAX_Z      = $0094
!V_MIN_TX     = $0096
!V_MAX_TX     = $0098
!V_MIN_TY     = $009A
!V_MAX_TY     = $009C
!V_X_MM       = $009E
!V_Y_MM       = $00A0
!V_Z_MM       = $00A2
!V_TH_ROW     = $00A4
!V_ROW_ID     = $00A6
!V_WL         = $00A8
!V_SOLID_W    = $00AA
!V_MAX_R      = $00AC
!V_END_BKT    = $00AE
!V_CNTA       = $00B0
!V_CNTB       = $00B2
!V_MORPH_DIFF = $00B4    ; 0 if Scene A & B share same bank
!V_REMAP_TAG  = $00B6
!V_MORPH_PRE  = $00B8    ; 1 = pre-partitioned bunny(32..111)+dragon(112..191) -> ZERO remap!
!V_PERSP_K    = $00BA    ; v9 Optical Dolly Zoom Q1.14 Row-2 scale ($0300=ortho, $4000=1.0x, $7600=Vertigo!)
!V_Z20        = $00BC    ; pre-scaled fmult(V_R20, V_PERSP_K)
!V_Z21        = $00BE    ; pre-scaled fmult(V_R21, V_PERSP_K)
!V_Z22        = $00C0    ; pre-scaled fmult(V_R22, V_PERSP_K)
!V_ANISO_OFF  = $00C2    ; v10: sidecar aniso_<scene>.bin offset inside Bank $47
!V_ANISO_BANK = $00C4    ; v10: $47 when anisotropic enabled for this scene, else 0!
!ANISO_STAMP_BANK = $47  ; v10: Bank $47 ($0000..$7FFF aniso_stamps.bin, $8000..$FFFF sidecars!)

; ---- MinGRU Fast Internal Scratch in $00D0..$010E (LMS/SMS 2-byte fast access!) ----
!MS_RET       = $00D0    ; leaf subroutine return PC
!MS_RET2      = $00D2    ; mid-level return PC
!MS_LAYER     = $00D4    ; layer index 0..1
!MS_LBASE     = $00D6    ; layer ROM offset ($2300, $2300+3304=$2FE8)
!MS_HL_PTR    = $00D8    ; h[l] SRAM ptr ($F600, $F640)
!MS_M_ROWS    = $00DA    ; rows M for TernaryMatVec
!MS_K_BYTES   = $00DC    ; K/4 packed bytes/row (16 for K=64, 8 for K=32)
!MS_WPTR      = $00DE    ; weight ROM offset
!MS_BPTR      = $00E0    ; bias ROM offset
!MS_MPTR      = $00E2    ; mult_q15 ROM offset
!MS_INPTR     = $00E4    ; input vector SRAM ptr
!MS_OUTPTR    = $00E6    ; output vector SRAM ptr
!MS_MODE      = $00E8    ; 0=plain, 1=res_add, 2=relu
!MS_ROW_LEFT  = $00EA    ; remaining rows counter
!MS_CUR_TOK   = $00EC    ; current input token 0..111
!MS_LO        = $00EE    ; sampling lo bound
!MS_HI        = $00F0    ; sampling hi bound
!MS_KLIM      = $00F2    ; min(8, hi - lo + 1)
!MS_EXP_BASE  = $00F4    ; $0300 + ((temp & 3) << 8)
!MS_V_IDX     = $00F6    ; loop index in Top-8 sampler

; ---- SRAM Buffer Regions ----
!BUCKET_HEAD  = $0200    ; 512 B ($0200..$03FF)
!FB_BASE      = $0400    ; 20,480 B ($0400..$53FF)
!PROJ_BASE    = $5400    ; 16,384 B ($5400..$93FF)
!VFX_BUF      = $9400    ; 12,288 B ($9400..$C3FF)
!UNIT_LOG     = $C400    ; v7: up to 4 KB ARAM unit upload log [dst u16, len u16, bytes...] for bsnes audit!
!H_SNAP_A     = $E800    ; v7: 128 B h_A snapshot (h0[64]+h1[64], 1975 Seed A after LEAD_A commit)
!H_SNAP_B     = $E880    ; v7: 128 B h_B snapshot (1994 Seed B after LEAD_B commit)
!H_SNAP_C     = $E900    ; v7: 128 B h_C snapshot (2029 Seed C after LEAD_C commit)
!REMAP_SRAM   = $EB00    ; 768 B ($EB00..$EDFF)
!NORM_BIN_SRAM = $EE00   ; 256 B ($EE00..$EEFF) gbuf_nbin_lut.bin!
!SIN_LUT_SRAM = $F000    ; 512 B ($F000..$F1FF)
!INV_Z_SRAM   = $F400    ; 512 B ($F400..$F5FF)

; ---- MinGRU Exclusive SRAM ($F600..$FFFF, EXACT ml/SPEC.md §3.1-3.2!) ----
!LLM_H0       = $F600    ; 64 B: persistent h[0][0..63] int8
!LLM_H1       = $F640    ; 64 B: persistent h[1][0..63] int8 (65C816 reads for Writing Bars!)
!M_CMD        = $F680    ; uint16: 0=INIT_SESSION, 1=STEP_PREFIX, 2=STEP_SAMPLE
!M_SEED       = $F682    ; uint16: session seed
!M_RNG        = $F684    ; uint16: persistent 16-bit Galois LFSR
!M_TOK        = $F686    ; uint16: input token (0..111); overwritten with M_OUT_TOK on M_CMD=2!
!M_LO         = $F688    ; uint16: inclusive lower bound (0..95)
!M_HI         = $F68A    ; uint16: inclusive upper bound (M_LO..95)
!M_TEMP       = $F68C    ; uint16: temp LUT index (0..3, default 1)
!M_OUT_TOK    = $F68E    ; uint16: sampled output token
!M_DONE       = $F690    ; uint16: cleared to 0 on entry, set to 1 before STOP
!M_STEP_CNT   = $F692    ; uint16: total forward_layers steps executed
!LLM_X        = $F700    ; 64 B: current activation x[64] int8
!LLM_TMP      = $F740    ; 64 B: z_pre[64] / FFN tmp[32] int8
!LLM_ZTMP     = $F780    ; 64 B: h_pre[64] int8
!LLM_LOGITS   = $F7C0    ; 96 B: logits[0..95] int8 ($F7C0..$F81F)
!TOP_IDX      = $F820    ; 16 B: 8 x int16
!TOP_VAL      = $F830    ; 16 B: 8 x int16
!TOP_W        = $F840    ; 16 B: 8 x int16
!TOK_RING     = $FA00    ; 512 B: generated token history
!UNIT_STAGE   = $FC00    ; 1,024 B: decoded ARAM unit staging buffer

; ---- ROM Bank $41 (File $10000..$1FFFF): 3DGS Math & Raster LUTs ----
!LUT_BANK      = $41
!SIN_LUT       = $0000    ; 512 B
!INV_Z_LUT     = $0200    ; 512 B
!GAUSS_OFF     = $0400    ; 32 B
!NORM_BIN_ROM  = $1A00    ; 256 B gbuf_nbin_lut.bin!
!THRESH_LUT    = $3000    ; 2,080 B
!R_META_OFF    = $3820    ; 64 B
!SPAN_PACKED   = $4000    ; 5,632 B
!MORPH_REMAP_A = $6800    ; 256 B
!MORPH_REMAP_B = $6900    ; 256 B
!STAMP_OP_OFF  = $7000    ; 35,344 B ($7000..$FA0F)

; ---- ROM Bank $42 (File $20000..$27FFF): MinGRU Weights (EXACT ml/SPEC.md §6.1!) ----
!ML_BANK       = $42
!ML_OFF_SIG    = $0100    ; 256 B SIGMOID_LUT[256] uint8
!ML_OFF_TANH   = $0200    ; 256 B TANH_LUT[256] int8
!ML_OFF_EXP0   = $0300    ; 1,024 B EXP_LUTS[4][256] uint8
!ML_OFF_EMB    = $0700    ; 7,168 B EMB[112][64] int8
!ML_OFF_LAYERS = $2300    ; 6,608 B LAYERS[2] (2 x 3,304 B = $0CE8/layer)
!ML_OFF_LM_W   = $3CD0    ; 1,536 B LM_HEAD weights (96 x 16 B)
!ML_OFF_LM_B   = $42D0    ; 96 B LM_HEAD bias_i8
!ML_OFF_LM_M   = $4330    ; 2 B LM_HEAD mult_q15
!ML_VOCAB_OFF  = $4400    ; 1,024 B vocab_tables.bin (at $42:4400 = Bank $04:$C400!)
!ML_SEEDS_OFF  = $4800    ; 32 B seed_table.bin (at $42:4800 = Bank $04:$C800!)
