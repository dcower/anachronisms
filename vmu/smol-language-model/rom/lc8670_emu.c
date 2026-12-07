/*
 * Cycle-accurate Sanyo LC8670 ("Potato") / Sega Dreamcast VMU Emulator
 *
 * Implements the full Sanyo LC8670 ISA per Marcus Comstedt's Dreamcast VMS
 * hardware specification (mc.pp.se/dc/vms/cpu.html & sfr.html) and cross-checked
 * against the waterbear v0.12.0 assembler/disassembler opcode table.
 *
 * Hardware invariants strictly enforced:
 *   - 64 KB Flash ROM space (0x0000..0xFFFF), read via instruction fetch and LDC
 *   - 512 bytes WRAM strictly partitioned into Bank 0 (256B) + Bank 1 (256B)
 *   - 192 bytes LCD XRAM across XBNK 0 (rows 0..15) & XBNK 1 (rows 16..31) + XBNK 2 icons
 *   - Stack always lives in RAM Bank 0 (SP init 0x7F, grows upward 0x80..0xFF)
 *   - Indirect addressing @R0/@R1 -> active RAM bank, @R2/@R3 -> SFR (0x100..0x1FF)
 *   - Hardware 16x8->24 unsigned MUL (7 cycles) and 16/8->16+8 DIV (7 cycles)
 *   - Timer 1 (T1CNT/T1LR/T1LC) piezo buzzer event telemetry
 *   - Port 3 (0x14C) active-low D-pad / A / B / MODE / SLEEP buttons
 */

#include <stdint.h>
#include <stdbool.h>
#include <string.h>

#define SFR_ACC    0x00
#define SFR_PSW    0x01
#define SFR_B      0x02
#define SFR_C      0x03
#define SFR_TRL    0x04
#define SFR_TRH    0x05
#define SFR_SP     0x06
#define SFR_PCON   0x07
#define SFR_IE     0x08
#define SFR_IP     0x09
#define SFR_EXT    0x0D
#define SFR_OCR    0x0E
#define SFR_T0CON  0x10
#define SFR_T0PRR  0x11
#define SFR_T0L    0x12
#define SFR_T0LR   0x13
#define SFR_T0H    0x14
#define SFR_T0HR   0x15
#define SFR_T1CNT  0x18
#define SFR_T1LC   0x1A
#define SFR_T1L    0x1B
#define SFR_T1HC   0x1C
#define SFR_T1H    0x1D
#define SFR_MCR    0x20
#define SFR_STAD   0x22
#define SFR_CNR    0x23
#define SFR_TDR    0x24
#define SFR_XBNK   0x25
#define SFR_VCCR   0x27
#define SFR_P1     0x44
#define SFR_P3     0x4C
#define SFR_P3DDR  0x4D
#define SFR_P3INT  0x4E
#define SFR_P7     0x5C
#define SFR_VSEL   0x63
#define SFR_VRMAD1 0x64
#define SFR_VRMAD2 0x65
#define SFR_VTRBF  0x66

#define PSW_CY     0x80
#define PSW_AC     0x40
#define PSW_IRBK1  0x10
#define PSW_IRBK0  0x08
#define PSW_OV     0x04
#define PSW_RAMBK0 0x02
#define PSW_P      0x01

#define MAX_BUZZ_EVENTS 4096

typedef struct {
    uint64_t cycle;
    uint8_t  on;
    uint8_t  t1lr;
    uint8_t  t1lc;
    uint8_t  pad;
} BuzzEvent;

typedef struct {
    uint8_t  rom[65536];
    uint8_t  ram[2][256];
    uint8_t  ram_touched[2][256]; /* bit 0 = read, bit 1 = write */
    uint8_t  sfr[256];
    uint8_t  xram[3][128];        /* 0x180..0x1FF mapped via XBNK 0..2 */

    uint16_t pc;
    uint8_t  t1lr_latch;
    uint8_t  t1hr_latch;
    uint8_t  p3_buttons;          /* active low: 0 = pressed, 1 = released */
    uint8_t  halted;
    uint8_t  sp_max;
    uint8_t  vtrbf_used;          /* tracks if VTRBF was ever touched (should stay 0) */

    uint64_t cycles;
    uint64_t instr_count;
    uint64_t mul_count;
    uint64_t div_count;
    uint64_t ldc_count;

    uint32_t buzz_count;
    uint8_t  buzz_active;
    BuzzEvent buzz_events[MAX_BUZZ_EVENTS];
} LC8670;

static inline uint8_t calc_parity(uint8_t v) {
    v ^= v >> 4;
    v ^= v >> 2;
    v ^= v >> 1;
    return v & 1;
}

static inline uint8_t cur_bank(const LC8670 *cpu) {
    return (cpu->sfr[SFR_PSW] & PSW_RAMBK0) ? 1 : 0;
}

static inline void set_flag(LC8670 *cpu, uint8_t mask, bool cond) {
    if (cond) cpu->sfr[SFR_PSW] |= mask;
    else      cpu->sfr[SFR_PSW] &= (uint8_t)~mask;
}

static inline uint8_t read_ram(LC8670 *cpu, uint8_t bank, uint8_t addr) {
    cpu->ram_touched[bank][addr] |= 1;
    return cpu->ram[bank][addr];
}

static inline void write_ram(LC8670 *cpu, uint8_t bank, uint8_t addr, uint8_t val) {
    cpu->ram_touched[bank][addr] |= 2;
    cpu->ram[bank][addr] = val;
}

static inline uint8_t read_sfr(LC8670 *cpu, uint8_t reg) {
    if (reg >= 0x80 && reg <= 0xFB) {
        uint8_t xbnk = cpu->sfr[SFR_XBNK] & 0x03;
        if (xbnk < 3) return cpu->xram[xbnk][reg - 0x80];
        return 0;
    }
    if (reg == SFR_PSW) {
        uint8_t p = calc_parity(cpu->sfr[SFR_ACC]);
        return (uint8_t)((cpu->sfr[SFR_PSW] & ~PSW_P) | p);
    }
    if (reg == SFR_P3) {
        return cpu->p3_buttons;
    }
    if (reg == SFR_VTRBF) {
        cpu->vtrbf_used = 1;
        return 0;
    }
    return cpu->sfr[reg];
}

static inline void log_buzz(LC8670 *cpu, uint8_t on) {
    if (cpu->buzz_count < MAX_BUZZ_EVENTS) {
        BuzzEvent *ev = &cpu->buzz_events[cpu->buzz_count++];
        ev->cycle = cpu->cycles;
        ev->on    = on;
        ev->t1lr  = cpu->t1lr_latch;
        ev->t1lc  = cpu->sfr[SFR_T1LC];
        ev->pad   = 0;
    }
    cpu->buzz_active = on;
}

static inline void write_sfr(LC8670 *cpu, uint8_t reg, uint8_t val) {
    if (reg >= 0x80 && reg <= 0xFB) {
        uint8_t xbnk = cpu->sfr[SFR_XBNK] & 0x03;
        if (xbnk < 3) cpu->xram[xbnk][reg - 0x80] = val;
        return;
    }
    if (reg == SFR_PSW) {
        /* P bit (bit 0) is read-only */
        cpu->sfr[SFR_PSW] = (uint8_t)(val & ~PSW_P);
        return;
    }
    if (reg == SFR_T1L) {
        cpu->t1lr_latch = val;
        cpu->sfr[SFR_T1L] = val;
        if (cpu->buzz_active) log_buzz(cpu, 1);
        return;
    }
    if (reg == SFR_T1H) {
        cpu->t1hr_latch = val;
        cpu->sfr[SFR_T1H] = val;
        return;
    }
    if (reg == SFR_T1LC) {
        cpu->sfr[SFR_T1LC] = val;
        if (cpu->buzz_active) log_buzz(cpu, 1);
        return;
    }
    if (reg == SFR_T1CNT) {
        uint8_t was_on = (cpu->sfr[SFR_T1CNT] & 0x40) ? 1 : 0;
        uint8_t now_on = (val & 0x40) ? 1 : 0;
        cpu->sfr[SFR_T1CNT] = val;
        if (now_on != was_on) {
            log_buzz(cpu, now_on);
        }
        return;
    }
    if (reg == SFR_PCON) {
        cpu->sfr[SFR_PCON] = val;
        if (val & 0x03) cpu->halted = 1;
        return;
    }
    if (reg == SFR_VTRBF) {
        cpu->vtrbf_used = 1;
        return;
    }
    cpu->sfr[reg] = val;
}

static inline uint8_t read_d9(LC8670 *cpu, uint16_t addr) {
    if (addr < 0x100) return read_ram(cpu, cur_bank(cpu), (uint8_t)addr);
    return read_sfr(cpu, (uint8_t)(addr - 0x100));
}

static inline void write_d9(LC8670 *cpu, uint16_t addr, uint8_t val) {
    if (addr < 0x100) write_ram(cpu, cur_bank(cpu), (uint8_t)addr, val);
    else              write_sfr(cpu, (uint8_t)(addr - 0x100), val);
}

static inline uint16_t resolve_ri(LC8670 *cpu, uint8_t ri) {
    /* IRBK1:IRBK0 in PSW bits 4:3 select base 0, 4, 8, or 12 in active RAM bank */
    uint8_t irbk = (cpu->sfr[SFR_PSW] >> 3) & 0x03;
    uint8_t ptr_addr = (uint8_t)((irbk << 2) | (ri & 0x03));
    uint8_t ptr = read_ram(cpu, cur_bank(cpu), ptr_addr);
    /* @R0, @R1 -> RAM (0x000..0x0FF); @R2, @R3 -> SFR (0x100..0x1FF) */
    return (ri & 0x02) ? (uint16_t)(0x100 | ptr) : (uint16_t)ptr;
}

static inline void push_byte(LC8670 *cpu, uint8_t val) {
    /* Stack ALWAYS lives in RAM Bank 0 and grows upward from 0x80 */
    uint8_t sp = (uint8_t)(cpu->sfr[SFR_SP] + 1);
    cpu->sfr[SFR_SP] = sp;
    if (sp > cpu->sp_max) cpu->sp_max = sp;
    write_ram(cpu, 0, sp, val);
}

static inline uint8_t pop_byte(LC8670 *cpu) {
    uint8_t sp = cpu->sfr[SFR_SP];
    uint8_t val = read_ram(cpu, 0, sp);
    cpu->sfr[SFR_SP] = (uint8_t)(sp - 1);
    return val;
}

static inline void do_add(LC8670 *cpu, uint8_t op, uint8_t carry_in) {
    uint8_t a = cpu->sfr[SFR_ACC];
    uint16_t res = (uint16_t)a + (uint16_t)op + (uint16_t)carry_in;
    uint8_t r8 = (uint8_t)res;
    set_flag(cpu, PSW_CY, res > 0xFF);
    set_flag(cpu, PSW_AC, ((a & 0x0F) + (op & 0x0F) + carry_in) > 0x0F);
    set_flag(cpu, PSW_OV, ((~(a ^ op)) & (a ^ r8) & 0x80) != 0);
    cpu->sfr[SFR_ACC] = r8;
}

static inline void do_sub(LC8670 *cpu, uint8_t op, uint8_t borrow_in) {
    uint8_t a = cpu->sfr[SFR_ACC];
    int16_t res = (int16_t)a - (int16_t)op - (int16_t)borrow_in;
    uint8_t r8 = (uint8_t)res;
    set_flag(cpu, PSW_CY, res < 0);
    set_flag(cpu, PSW_AC, ((int16_t)(a & 0x0F) - (int16_t)(op & 0x0F) - (int16_t)borrow_in) < 0);
    set_flag(cpu, PSW_OV, ((a ^ op) & (a ^ r8) & 0x80) != 0);
    cpu->sfr[SFR_ACC] = r8;
}

void emu_reset(LC8670 *cpu) {
    memset(cpu->ram, 0, sizeof(cpu->ram));
    memset(cpu->ram_touched, 0, sizeof(cpu->ram_touched));
    memset(cpu->sfr, 0, sizeof(cpu->sfr));
    memset(cpu->xram, 0, sizeof(cpu->xram));

    cpu->pc = 0x0000;
    cpu->sfr[SFR_PSW]  = PSW_RAMBK0; /* VMU firmware selects Bank 1 on game entry */
    cpu->sfr[SFR_SP]   = 0x7F;
    cpu->sfr[SFR_OCR]  = 0x81;       /* 600 kHz RC / 6 = 100 kHz cycle rate */
    cpu->sfr[SFR_MCR]  = 0x09;       /* LCD graphics mode + refresh ON */
    cpu->sfr[SFR_VCCR] = 0x80;       /* LCD display ON */
    cpu->sfr[SFR_P7]   = 0x02;       /* battery OK, standalone */
    cpu->p3_buttons    = 0xFF;       /* no buttons pressed */
    cpu->t1lr_latch    = 0;
    cpu->t1hr_latch    = 0;
    cpu->halted        = 0;
    cpu->sp_max        = 0x7F;
    cpu->vtrbf_used    = 0;
    cpu->cycles        = 0;
    cpu->instr_count   = 0;
    cpu->mul_count     = 0;
    cpu->div_count     = 0;
    cpu->ldc_count     = 0;
    cpu->buzz_count    = 0;
    cpu->buzz_active   = 0;
}

void emu_load_rom(LC8670 *cpu, const uint8_t *data, uint32_t len) {
    memset(cpu->rom, 0, sizeof(cpu->rom));
    if (len > 65536) len = 65536;
    memcpy(cpu->rom, data, len);
    emu_reset(cpu);
}

void emu_set_buttons(LC8670 *cpu, uint8_t p3_active_low) {
    if (p3_active_low != cpu->p3_buttons) {
        cpu->p3_buttons = p3_active_low;
        cpu->halted = 0;
    }
}

static inline uint8_t fetch8(LC8670 *cpu) {
    uint8_t b = cpu->rom[cpu->pc];
    cpu->pc = (uint16_t)(cpu->pc + 1);
    return b;
}

/* Execute one LC8670 instruction. Returns cycles consumed. */
uint32_t emu_step(LC8670 *cpu) {
    if (cpu->halted) {
        cpu->cycles += 1;
        return 1;
    }

    uint8_t op = fetch8(cpu);
    uint8_t hi = op >> 4;
    uint8_t lo = op & 0x0F;
    uint32_t cyc = 1;
    cpu->instr_count++;

    /* Special bit-manipulation and 12-bit jump/call instructions occupy lo >= 8 */
    if (lo >= 8) {
        uint8_t b3 = op & 0x07;
        uint16_t d9_hi = ((op >> 4) & 0x01) ? 0x100 : 0x000;
        switch (op >> 5) {
            case 0: { /* CALL a12: 000 a11 1 a10 a9 a8 | a7..a0 */
                uint8_t lo8 = fetch8(cpu);
                uint16_t a12 = (uint16_t)(((op & 0x10) << 7) | ((op & 0x07) << 8) | lo8);
                uint16_t ret = cpu->pc;
                push_byte(cpu, (uint8_t)(ret & 0xFF));
                push_byte(cpu, (uint8_t)(ret >> 8));
                cpu->pc = (uint16_t)((ret & 0xF000) | a12);
                cyc = 2;
                break;
            }
            case 1: { /* JMP a12: 001 a11 1 a10 a9 a8 | a7..a0 */
                uint8_t lo8 = fetch8(cpu);
                uint16_t a12 = (uint16_t)(((op & 0x10) << 7) | ((op & 0x07) << 8) | lo8);
                cpu->pc = (uint16_t)((cpu->pc & 0xF000) | a12);
                cyc = 2;
                break;
            }
            case 2: { /* BPC d9, b3, r8: 010 d8 1 b2 b1 b0 | d7..d0 | r7..r0 */
                uint16_t addr = d9_hi | fetch8(cpu);
                int8_t rel = (int8_t)fetch8(cpu);
                uint8_t v = read_d9(cpu, addr);
                if (v & (1u << b3)) {
                    write_d9(cpu, addr, (uint8_t)(v & ~(1u << b3)));
                    cpu->pc = (uint16_t)(cpu->pc + rel);
                }
                cyc = 2;
                break;
            }
            case 3: { /* BP d9, b3, r8: 011 d8 1 b2 b1 b0 | d7..d0 | r7..r0 */
                uint16_t addr = d9_hi | fetch8(cpu);
                int8_t rel = (int8_t)fetch8(cpu);
                uint8_t v = read_d9(cpu, addr);
                if (v & (1u << b3)) {
                    cpu->pc = (uint16_t)(cpu->pc + rel);
                }
                cyc = 2;
                break;
            }
            case 4: { /* BN d9, b3, r8: 100 d8 1 b2 b1 b0 | d7..d0 | r7..r0 */
                uint16_t addr = d9_hi | fetch8(cpu);
                int8_t rel = (int8_t)fetch8(cpu);
                uint8_t v = read_d9(cpu, addr);
                if (!(v & (1u << b3))) {
                    cpu->pc = (uint16_t)(cpu->pc + rel);
                }
                cyc = 2;
                break;
            }
            case 5: { /* NOT1 d9, b3: 101 d8 1 b2 b1 b0 | d7..d0 */
                uint16_t addr = d9_hi | fetch8(cpu);
                uint8_t v = read_d9(cpu, addr);
                write_d9(cpu, addr, (uint8_t)(v ^ (1u << b3)));
                cyc = 1;
                break;
            }
            case 6: { /* CLR1 d9, b3: 110 d8 1 b2 b1 b0 | d7..d0 */
                uint16_t addr = d9_hi | fetch8(cpu);
                uint8_t v = read_d9(cpu, addr);
                write_d9(cpu, addr, (uint8_t)(v & ~(1u << b3)));
                cyc = 1;
                break;
            }
            case 7: { /* SET1 d9, b3: 111 d8 1 b2 b1 b0 | d7..d0 */
                uint16_t addr = d9_hi | fetch8(cpu);
                uint8_t v = read_d9(cpu, addr);
                write_d9(cpu, addr, (uint8_t)(v | (1u << b3)));
                cyc = 1;
                break;
            }
        }
        cpu->cycles += cyc;
        return cyc;
    }

    /* lo in 0..7 */
    switch (hi) {
        case 0x0:
            if (lo == 0) { /* NOP */
                cyc = 1;
            } else if (lo == 1) { /* BR r8 */
                int8_t rel = (int8_t)fetch8(cpu);
                cpu->pc = (uint16_t)(cpu->pc + rel);
                cyc = 2;
            } else if (lo == 2 || lo == 3) { /* LD d9 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                cpu->sfr[SFR_ACC] = read_d9(cpu, addr);
                cyc = 1;
            } else { /* LD @Ri */
                uint16_t addr = resolve_ri(cpu, lo & 3);
                cpu->sfr[SFR_ACC] = read_d9(cpu, addr);
                cyc = 1;
            }
            break;

        case 0x1:
            if (lo == 0) { /* CALLR r16 */
                uint8_t rlo = fetch8(cpu);
                uint8_t rhi = fetch8(cpu);
                uint16_t r16 = (uint16_t)(((uint16_t)rhi << 8) | rlo);
                uint16_t ret = cpu->pc;
                push_byte(cpu, (uint8_t)(ret & 0xFF));
                push_byte(cpu, (uint8_t)(ret >> 8));
                cpu->pc = (uint16_t)(ret - 1 + r16);
                cyc = 4;
            } else if (lo == 1) { /* BRF r16 */
                uint8_t rlo = fetch8(cpu);
                uint8_t rhi = fetch8(cpu);
                uint16_t r16 = (uint16_t)(((uint16_t)rhi << 8) | rlo);
                cpu->pc = (uint16_t)(cpu->pc - 1 + r16);
                cyc = 4;
            } else if (lo == 2 || lo == 3) { /* ST d9 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                write_d9(cpu, addr, cpu->sfr[SFR_ACC]);
                cyc = 1;
            } else { /* ST @Ri */
                uint16_t addr = resolve_ri(cpu, lo & 3);
                write_d9(cpu, addr, cpu->sfr[SFR_ACC]);
                cyc = 1;
            }
            break;

        case 0x2:
            if (lo == 0) { /* CALLF a16 (big-endian) */
                uint8_t ahi = fetch8(cpu);
                uint8_t alo = fetch8(cpu);
                uint16_t ret = cpu->pc;
                push_byte(cpu, (uint8_t)(ret & 0xFF));
                push_byte(cpu, (uint8_t)(ret >> 8));
                cpu->pc = (uint16_t)(((uint16_t)ahi << 8) | alo);
                cyc = 2;
            } else if (lo == 1) { /* JMPF a16 (big-endian) */
                uint8_t ahi = fetch8(cpu);
                uint8_t alo = fetch8(cpu);
                cpu->pc = (uint16_t)(((uint16_t)ahi << 8) | alo);
                cyc = 2;
            } else if (lo == 2 || lo == 3) { /* MOV #i8, d9 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                uint8_t imm = fetch8(cpu);
                write_d9(cpu, addr, imm);
                cyc = 2;
            } else { /* MOV #i8, @Rj */
                uint8_t imm = fetch8(cpu);
                uint16_t addr = resolve_ri(cpu, lo & 3);
                write_d9(cpu, addr, imm);
                cyc = 1;
            }
            break;

        case 0x3:
            if (lo == 0) { /* MUL: {ACC, C} * B -> {B, ACC, C} */
                uint32_t lhs = ((uint32_t)cpu->sfr[SFR_ACC] << 8) | (uint32_t)cpu->sfr[SFR_C];
                uint32_t prod = lhs * (uint32_t)cpu->sfr[SFR_B];
                cpu->sfr[SFR_B]   = (uint8_t)((prod >> 16) & 0xFF);
                cpu->sfr[SFR_ACC] = (uint8_t)((prod >> 8) & 0xFF);
                cpu->sfr[SFR_C]   = (uint8_t)(prod & 0xFF);
                set_flag(cpu, PSW_CY, false);
                set_flag(cpu, PSW_OV, prod > 0xFFFF);
                cpu->mul_count++;
                cyc = 7;
            } else if (lo == 1) { /* BE #i8, r8 */
                uint8_t imm = fetch8(cpu);
                int8_t rel = (int8_t)fetch8(cpu);
                uint8_t a = cpu->sfr[SFR_ACC];
                set_flag(cpu, PSW_CY, a < imm);
                if (a == imm) cpu->pc = (uint16_t)(cpu->pc + rel);
                cyc = 2;
            } else if (lo == 2 || lo == 3) { /* BE d9, r8 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                int8_t rel = (int8_t)fetch8(cpu);
                uint8_t v = read_d9(cpu, addr);
                uint8_t a = cpu->sfr[SFR_ACC];
                set_flag(cpu, PSW_CY, a < v);
                if (a == v) cpu->pc = (uint16_t)(cpu->pc + rel);
                cyc = 2;
            } else { /* BE @Rj, #i8, r8 */
                uint8_t imm = fetch8(cpu);
                int8_t rel = (int8_t)fetch8(cpu);
                uint8_t v = read_d9(cpu, resolve_ri(cpu, lo & 3));
                set_flag(cpu, PSW_CY, v < imm);
                if (v == imm) cpu->pc = (uint16_t)(cpu->pc + rel);
                cyc = 2;
            }
            break;

        case 0x4:
            if (lo == 0) { /* DIV: {ACC, C} / B -> quot {ACC, C}, rem B */
                uint16_t num = ((uint16_t)cpu->sfr[SFR_ACC] << 8) | (uint16_t)cpu->sfr[SFR_C];
                uint8_t den = cpu->sfr[SFR_B];
                set_flag(cpu, PSW_CY, false);
                if (den == 0) {
                    cpu->sfr[SFR_ACC] = 0xFF;
                    cpu->sfr[SFR_C]   = 0xFF;
                    set_flag(cpu, PSW_OV, true);
                } else {
                    uint16_t q = num / den;
                    uint8_t  r = (uint8_t)(num % den);
                    cpu->sfr[SFR_ACC] = (uint8_t)(q >> 8);
                    cpu->sfr[SFR_C]   = (uint8_t)(q & 0xFF);
                    cpu->sfr[SFR_B]   = r;
                    set_flag(cpu, PSW_OV, false);
                }
                cpu->div_count++;
                cyc = 7;
            } else if (lo == 1) { /* BNE #i8, r8 */
                uint8_t imm = fetch8(cpu);
                int8_t rel = (int8_t)fetch8(cpu);
                uint8_t a = cpu->sfr[SFR_ACC];
                set_flag(cpu, PSW_CY, a < imm);
                if (a != imm) cpu->pc = (uint16_t)(cpu->pc + rel);
                cyc = 2;
            } else if (lo == 2 || lo == 3) { /* BNE d9, r8 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                int8_t rel = (int8_t)fetch8(cpu);
                uint8_t v = read_d9(cpu, addr);
                uint8_t a = cpu->sfr[SFR_ACC];
                set_flag(cpu, PSW_CY, a < v);
                if (a != v) cpu->pc = (uint16_t)(cpu->pc + rel);
                cyc = 2;
            } else { /* BNE @Rj, #i8, r8 */
                uint8_t imm = fetch8(cpu);
                int8_t rel = (int8_t)fetch8(cpu);
                uint8_t v = read_d9(cpu, resolve_ri(cpu, lo & 3));
                set_flag(cpu, PSW_CY, v < imm);
                if (v != imm) cpu->pc = (uint16_t)(cpu->pc + rel);
                cyc = 2;
            }
            break;

        case 0x5:
            if (lo == 2 || lo == 3) { /* DBNZ d9, r8 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                int8_t rel = (int8_t)fetch8(cpu);
                uint8_t v = (uint8_t)(read_d9(cpu, addr) - 1);
                write_d9(cpu, addr, v);
                if (v != 0) cpu->pc = (uint16_t)(cpu->pc + rel);
                cyc = 2;
            } else if (lo >= 4) { /* DBNZ @Ri, r8 */
                int8_t rel = (int8_t)fetch8(cpu);
                uint16_t addr = resolve_ri(cpu, lo & 3);
                uint8_t v = (uint8_t)(read_d9(cpu, addr) - 1);
                write_d9(cpu, addr, v);
                if (v != 0) cpu->pc = (uint16_t)(cpu->pc + rel);
                cyc = 2;
            }
            break;

        case 0x6:
            if (lo == 0 || lo == 1) { /* PUSH d9 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                push_byte(cpu, read_d9(cpu, addr));
                cyc = 2;
            } else if (lo == 2 || lo == 3) { /* INC d9 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                write_d9(cpu, addr, (uint8_t)(read_d9(cpu, addr) + 1));
                cyc = 1;
            } else { /* INC @Ri */
                uint16_t addr = resolve_ri(cpu, lo & 3);
                write_d9(cpu, addr, (uint8_t)(read_d9(cpu, addr) + 1));
                cyc = 1;
            }
            break;

        case 0x7:
            if (lo == 0 || lo == 1) { /* POP d9 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                write_d9(cpu, addr, pop_byte(cpu));
                cyc = 2;
            } else if (lo == 2 || lo == 3) { /* DEC d9 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                write_d9(cpu, addr, (uint8_t)(read_d9(cpu, addr) - 1));
                cyc = 1;
            } else { /* DEC @Ri */
                uint16_t addr = resolve_ri(cpu, lo & 3);
                write_d9(cpu, addr, (uint8_t)(read_d9(cpu, addr) - 1));
                cyc = 1;
            }
            break;

        case 0x8:
            if (lo == 0) { /* BZ r8 */
                int8_t rel = (int8_t)fetch8(cpu);
                if (cpu->sfr[SFR_ACC] == 0) cpu->pc = (uint16_t)(cpu->pc + rel);
                cyc = 2;
            } else if (lo == 1) { /* ADD #i8 */
                do_add(cpu, fetch8(cpu), 0);
                cyc = 1;
            } else if (lo == 2 || lo == 3) { /* ADD d9 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                do_add(cpu, read_d9(cpu, addr), 0);
                cyc = 1;
            } else { /* ADD @Ri */
                do_add(cpu, read_d9(cpu, resolve_ri(cpu, lo & 3)), 0);
                cyc = 1;
            }
            break;

        case 0x9:
            if (lo == 0) { /* BNZ r8 */
                int8_t rel = (int8_t)fetch8(cpu);
                if (cpu->sfr[SFR_ACC] != 0) cpu->pc = (uint16_t)(cpu->pc + rel);
                cyc = 2;
            } else if (lo == 1) { /* ADDC #i8 */
                uint8_t cy = (cpu->sfr[SFR_PSW] & PSW_CY) ? 1 : 0;
                do_add(cpu, fetch8(cpu), cy);
                cyc = 1;
            } else if (lo == 2 || lo == 3) { /* ADDC d9 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                uint8_t cy = (cpu->sfr[SFR_PSW] & PSW_CY) ? 1 : 0;
                do_add(cpu, read_d9(cpu, addr), cy);
                cyc = 1;
            } else { /* ADDC @Ri */
                uint8_t cy = (cpu->sfr[SFR_PSW] & PSW_CY) ? 1 : 0;
                do_add(cpu, read_d9(cpu, resolve_ri(cpu, lo & 3)), cy);
                cyc = 1;
            }
            break;

        case 0xA:
            if (lo == 0) { /* RET */
                uint8_t phi = pop_byte(cpu);
                uint8_t plo = pop_byte(cpu);
                cpu->pc = (uint16_t)(((uint16_t)phi << 8) | plo);
                cyc = 2;
            } else if (lo == 1) { /* SUB #i8 */
                do_sub(cpu, fetch8(cpu), 0);
                cyc = 1;
            } else if (lo == 2 || lo == 3) { /* SUB d9 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                do_sub(cpu, read_d9(cpu, addr), 0);
                cyc = 1;
            } else { /* SUB @Ri */
                do_sub(cpu, read_d9(cpu, resolve_ri(cpu, lo & 3)), 0);
                cyc = 1;
            }
            break;

        case 0xB:
            if (lo == 0) { /* RETI */
                uint8_t phi = pop_byte(cpu);
                uint8_t plo = pop_byte(cpu);
                cpu->pc = (uint16_t)(((uint16_t)phi << 8) | plo);
                cyc = 2;
            } else if (lo == 1) { /* SUBC #i8 */
                uint8_t cy = (cpu->sfr[SFR_PSW] & PSW_CY) ? 1 : 0;
                do_sub(cpu, fetch8(cpu), cy);
                cyc = 1;
            } else if (lo == 2 || lo == 3) { /* SUBC d9 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                uint8_t cy = (cpu->sfr[SFR_PSW] & PSW_CY) ? 1 : 0;
                do_sub(cpu, read_d9(cpu, addr), cy);
                cyc = 1;
            } else { /* SUBC @Ri */
                uint8_t cy = (cpu->sfr[SFR_PSW] & PSW_CY) ? 1 : 0;
                do_sub(cpu, read_d9(cpu, resolve_ri(cpu, lo & 3)), cy);
                cyc = 1;
            }
            break;

        case 0xC:
            if (lo == 0) { /* ROR */
                uint8_t a = cpu->sfr[SFR_ACC];
                cpu->sfr[SFR_ACC] = (uint8_t)((a >> 1) | ((a & 1) << 7));
                cyc = 1;
            } else if (lo == 1) { /* LDC: ACC = ROM[TRH:TRL + ACC] */
                uint16_t base = ((uint16_t)cpu->sfr[SFR_TRH] << 8) | (uint16_t)cpu->sfr[SFR_TRL];
                uint16_t addr = (uint16_t)(base + (uint16_t)cpu->sfr[SFR_ACC]);
                cpu->sfr[SFR_ACC] = cpu->rom[addr];
                cpu->ldc_count++;
                cyc = 2;
            } else if (lo == 2 || lo == 3) { /* XCH d9 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                uint8_t tmp = read_d9(cpu, addr);
                write_d9(cpu, addr, cpu->sfr[SFR_ACC]);
                cpu->sfr[SFR_ACC] = tmp;
                cyc = 1;
            } else { /* XCH @Ri */
                uint16_t addr = resolve_ri(cpu, lo & 3);
                uint8_t tmp = read_d9(cpu, addr);
                write_d9(cpu, addr, cpu->sfr[SFR_ACC]);
                cpu->sfr[SFR_ACC] = tmp;
                cyc = 1;
            }
            break;

        case 0xD:
            if (lo == 0) { /* RORC */
                uint8_t a = cpu->sfr[SFR_ACC];
                uint8_t old_cy = (cpu->sfr[SFR_PSW] & PSW_CY) ? 0x80 : 0x00;
                set_flag(cpu, PSW_CY, (a & 1) != 0);
                cpu->sfr[SFR_ACC] = (uint8_t)((a >> 1) | old_cy);
                cyc = 1;
            } else if (lo == 1) { /* OR #i8 */
                cpu->sfr[SFR_ACC] |= fetch8(cpu);
                cyc = 1;
            } else if (lo == 2 || lo == 3) { /* OR d9 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                cpu->sfr[SFR_ACC] |= read_d9(cpu, addr);
                cyc = 1;
            } else { /* OR @Ri */
                cpu->sfr[SFR_ACC] |= read_d9(cpu, resolve_ri(cpu, lo & 3));
                cyc = 1;
            }
            break;

        case 0xE:
            if (lo == 0) { /* ROL */
                uint8_t a = cpu->sfr[SFR_ACC];
                cpu->sfr[SFR_ACC] = (uint8_t)((a << 1) | (a >> 7));
                cyc = 1;
            } else if (lo == 1) { /* AND #i8 */
                cpu->sfr[SFR_ACC] &= fetch8(cpu);
                cyc = 1;
            } else if (lo == 2 || lo == 3) { /* AND d9 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                cpu->sfr[SFR_ACC] &= read_d9(cpu, addr);
                cyc = 1;
            } else { /* AND @Ri */
                cpu->sfr[SFR_ACC] &= read_d9(cpu, resolve_ri(cpu, lo & 3));
                cyc = 1;
            }
            break;

        case 0xF:
            if (lo == 0) { /* ROLC */
                uint8_t a = cpu->sfr[SFR_ACC];
                uint8_t old_cy = (cpu->sfr[SFR_PSW] & PSW_CY) ? 1 : 0;
                set_flag(cpu, PSW_CY, (a & 0x80) != 0);
                cpu->sfr[SFR_ACC] = (uint8_t)((a << 1) | old_cy);
                cyc = 1;
            } else if (lo == 1) { /* XOR #i8 */
                cpu->sfr[SFR_ACC] ^= fetch8(cpu);
                cyc = 1;
            } else if (lo == 2 || lo == 3) { /* XOR d9 */
                uint16_t addr = ((uint16_t)(lo & 1) << 8) | fetch8(cpu);
                cpu->sfr[SFR_ACC] ^= read_d9(cpu, addr);
                cyc = 1;
            } else { /* XOR @Ri */
                cpu->sfr[SFR_ACC] ^= read_d9(cpu, resolve_ri(cpu, lo & 3));
                cyc = 1;
            }
            break;
    }

    cpu->cycles += cyc;
    return cyc;
}

/* Run up to max_cycles, stopping early if PC == stop_pc (set 0xFFFF to disable) or halted.
 * Returns 1 if stopped at stop_pc, 2 if halted, 0 if cycle budget reached. */
int emu_run(LC8670 *cpu, uint64_t max_cycles, uint32_t stop_pc) {
    uint64_t end = cpu->cycles + max_cycles;
    while (cpu->cycles < end) {
        if (stop_pc <= 0xFFFF && cpu->pc == (uint16_t)stop_pc) return 1;
        if (cpu->halted) return 2;
        emu_step(cpu);
    }
    return 0;
}

/* Decode the 48x32 monochrome LCD from XRAM banks 0 and 1 into out_pixels[32*48] (0 or 1). */
void emu_get_lcd(const LC8670 *cpu, uint8_t *out_pixels) {
    for (int y = 0; y < 32; y++) {
        int bank = (y >= 16) ? 1 : 0;
        int row  = y & 15;
        int base = ((row >> 1) << 4) + ((row & 1) ? 6 : 0);
        for (int col = 0; col < 6; col++) {
            uint8_t b = cpu->xram[bank][base + col];
            for (int bit = 0; bit < 8; bit++) {
                out_pixels[y * 48 + col * 8 + bit] = (b & (0x80 >> bit)) ? 1 : 0;
            }
        }
    }
}

uint32_t emu_struct_size(void) {
    return (uint32_t)sizeof(LC8670);
}
