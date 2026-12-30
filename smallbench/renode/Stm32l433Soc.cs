// Just enough of an STM32L433 for unmodified CircuitPython firmware to boot and run Python.
//
// Renode supplies the Cortex-M4F core, NVIC, SysTick, flash and RAM. This one peripheral covers
// the bus from 0x40000000 to 0x5006FFFF and models only what the firmware waits on or uses:
//   - oscillators and the PLL are ready as soon as they are switched on;
//   - the RTC runs from a 32768 Hz crystal: calendar, subseconds, wakeup timer and alarms,
//     which reach the NVIC through EXTI;
//   - flash pages erase and program instantly;
//   - the ADC always has a conversion ready; UARTs are always ready to transmit.
// Everything else is plain storage. No USB host is attached.
using System;
using Antmicro.Renode.Core;
using Antmicro.Renode.Peripherals.Bus;
using Antmicro.Renode.Peripherals.CPU;
using Antmicro.Renode.Peripherals.Memory;
using Antmicro.Renode.Peripherals.Timers;
using Antmicro.Renode.Time;

namespace Antmicro.Renode.Peripherals.Miscellaneous
{
    public class Stm32l433Soc : IBytePeripheral, IWordPeripheral, IDoubleWordPeripheral, IKnownSize
    {
        public Stm32l433Soc(IMachine machine, MappedMemory flash)
        {
            this.machine = machine;
            this.flash = flash;
            RtcWakeupIRQ = new GPIO();
            RtcAlarmIRQ = new GPIO();
            count = new ComparingTimer(machine.ClockSource, 32768, this, "rtc", limit: 0xFFFFFFFF, direction: Direction.Ascending, enabled: true, workMode: WorkMode.Periodic, eventEnabled: true, compare: 0xFFFFFFFF);
            count.CompareReached += AlarmReached;
            wakeup = new LimitTimer(machine.ClockSource, 16384, this, "wut", limit: 16, direction: Direction.Ascending, enabled: false, workMode: WorkMode.Periodic, eventEnabled: true);
            wakeup.LimitReached += () => SetRtcFlags(WUTF);
            Reset();
        }

        public void Reset()
        {
            store.Clear();
            store[RCC] = 0x63;                  // MSI on and ready
            store[PWR] = 0x200;                 // voltage range 1
            store[FLASH + 0x14] = 0xC0000000;   // locked
            store[FLASH + 0x20] = 0xFFEFF8AA;   // option bytes as delivered
            store[RTC + 0x10] = 0x007F00FF;     // PRER
            store[RTC + 0x14] = 0xFFFF;         // WUTR
            count.Reset();
            count.Enabled = true;
            wakeup.Reset();
            wakeup.Enabled = false;
            epoch = new DateTime(2000, 1, 1);
            epochCount = readCount = 0;
            rtcFlags = exti = 0;
            keys = 0;
            adcFlags = 0;
            random = 0x12345678;
            RtcWakeupIRQ.Unset();
            RtcAlarmIRQ.Unset();
        }

        public uint ReadDoubleWord(long offset) => Read((uint)offset);
        public ushort ReadWord(long offset) => (ushort)RegisterFile.Part(Read((uint)offset & ~3u), (uint)offset, 2);
        public byte ReadByte(long offset) => (byte)RegisterFile.Part(Read((uint)offset & ~3u), (uint)offset, 1);
        public void WriteDoubleWord(long offset, uint value) => Write((uint)offset, value);
        public void WriteWord(long offset, ushort value) => store.Save((uint)offset, value, 2);
        public void WriteByte(long offset, byte value) => store.Save((uint)offset, value, 1);

        public GPIO RtcWakeupIRQ { get; }
        public GPIO RtcAlarmIRQ { get; }
        public long Size => 0x10070000;

        private uint Read(uint a)
        {
            var reg = a & 0x3FF;
            var v = store[a];
            switch(a & ~0x3FFu)
            {
                case RCC:
                    if(reg == 0x00) return Follow(Follow(Follow(Follow(Follow(v, 0, 1), 8, 10), 16, 17), 24, 25), 26, 27);
                    if(reg == 0x08) return (v & ~0xCu) | ((v & 3) << 2);
                    if(reg == 0x90 || reg == 0x94 || reg == 0x98) return Follow(v, 0, 1);
                    break;
                case PWR:
                    if(reg == 0x10 || reg == 0x14) return 0; // no flags, regulator settled
                    break;
                case FLASH:
                    if(reg == 0x10) return 0;                // never busy, no error
                    break;
                case EXTI:
                    if(reg == 0x14) return exti;
                    break;
                case RTC:
                    return RtcRead(reg, v);
                case ADC:
                    if(reg == 0x00) return adcFlags;
                    if(reg == 0x08) return v & ~0x80000016u; // calibration, start and stop finish at once
                    if(reg == 0x40) { adcFlags &= ~4u; return 0x7A3; }
                    break;
                case RNG:
                    if(reg == 0x04) return 1;
                    if(reg == 0x08) { random ^= random << 13; random ^= random >> 17; random ^= random << 5; return random; }
                    break;
                case USART1: case USART2: case USART3: case LPUART1:
                    if(reg == 0x1C) return 0x006000C0;       // transmitter empty, enabled
                    break;
            }
            if(a >= GPIOA && a < GPIOA + 0x2000 && reg == 0x10)
            {
                uint mode = store[a - 0x10], pull = store[a - 4], odr = store[a + 4], pins = 0;
                for(var i = 0; i < 16; i++)
                {
                    var isOutput = ((mode >> (2 * i)) & 3) == 1;
                    pins |= (isOutput ? (odr >> i) & 1 : ((pull >> (2 * i)) & 3) == 1 ? 1u : 0u) << i;
                }
                return pins;
            }
            return v;
        }

        private void Write(uint a, uint v)
        {
            var reg = a & 0x3FF;
            switch(a & ~0x3FFu)
            {
                case FLASH:
                    FlashWrite(reg, v);
                    return;
                case EXTI:
                    if(reg == 0x14) { exti &= ~v; UpdateIrqs(); return; }
                    store[a] = v;
                    UpdateIrqs();
                    return;
                case RTC:
                    RtcWrite(reg, v);
                    return;
                case ADC:
                    if(reg == 0x00) { adcFlags &= ~v; return; }
                    if(reg == 0x08) { if((v & 1) != 0) adcFlags |= 1; if((v & 4) != 0) adcFlags |= 0xC; if((v & 2) != 0) v &= ~3u; }
                    break;
            }
            if(a >= GPIOA && a < GPIOA + 0x2000)
            {
                var odr = (a & ~0x3FFu) + 0x14;
                if(reg == 0x18) { store[odr] = (store[odr] & ~(v >> 16)) | (v & 0xFFFF); return; }
                if(reg == 0x28) { store[odr] &= ~v; return; }
            }
            store[a] = v;
        }

        // Copy an "on" bit to its "ready" bit.
        private static uint Follow(uint v, int on, int ready) => (v & ~(1u << ready)) | (((v >> on) & 1) << ready);

        private void FlashWrite(uint reg, uint v)
        {
            const uint Lock = 0x80000000, Start = 0x10000, PageErase = 2;
            if(reg == 0x08)
            {
                keys = v == 0x45670123 ? 1 : v == 0xCDEF89AB && keys == 1 ? 2 : 0;
                if(keys == 2)
                {
                    store[FLASH + 0x14] &= ~Lock;
                }
                return;
            }
            if(reg == 0x14)
            {
                if((store[FLASH + 0x14] & Lock) != 0)
                {
                    return;
                }
                if((v & Start) != 0 && (v & PageErase) != 0)
                {
                    var ones = new byte[2048];
                    Array.Fill(ones, (byte)0xFF);
                    flash.WriteBytes(((v >> 3) & 0xFF) * 2048, ones, 0, ones.Length);
                }
                v &= ~Start;
            }
            // Programming needs no action: the store to flash already went to memory.
            store[FLASH + reg] = v;
        }

        private uint RtcRead(uint reg, uint v)
        {
            if(reg == 0x28)
            {
                readCount = Now();
                return 32767 - (uint)((readCount - epochCount) % 32768);
            }
            if(reg == 0x00 || reg == 0x04)
            {
                // Software reads SSR first, so TR and DR belong to the moment of that read, as they
                // do in the chip's shadow registers. It also saves bringing the clock up to date.
                var t = epoch.AddSeconds((Math.Max(readCount, epochCount) - epochCount) / 32768);
                return reg == 0x00
                    ? Bcd(t.Hour) << 16 | Bcd(t.Minute) << 8 | Bcd(t.Second)
                    : Bcd(t.Year - 2000) << 16 | (uint)(t.DayOfWeek == DayOfWeek.Sunday ? 7 : (int)t.DayOfWeek) << 13 | Bcd(t.Month) << 8 | Bcd(t.Day);
            }
            if(reg == 0x0C)
            {
                var cr = store[RTC + 8];
                // Write flags follow the enables, shadow registers are always in sync.
                return rtcFlags | (~(cr >> 8) & 7) | 0x20 | ((v & 0x80) != 0 ? 0xC0u : 0u);
            }
            return v;
        }

        private void RtcWrite(uint reg, uint v)
        {
            var old = store[RTC + reg];
            store[RTC + reg] = v;
            switch(reg)
            {
                case 0x00: // calendar writes are made in init mode, so start again from the new time
                    epoch = Calendar().Date.AddHours(FromBcd((v >> 16) & 0x3F)).AddMinutes(FromBcd((v >> 8) & 0x7F)).AddSeconds(FromBcd(v & 0x7F));
                    epochCount = Now();
                    break;
                case 0x04:
                    epoch = new DateTime(2000 + FromBcd((v >> 16) & 0xFF), FromBcd((v >> 8) & 0x1F), FromBcd(v & 0x3F)).Add(Calendar().TimeOfDay);
                    epochCount = Now();
                    break;
                case 0x08:
                    if((v & WUTE) != 0 && (old & WUTE) == 0)
                    {
                        if((v & 7) != 3)
                        {
                            throw new ArgumentException("RTC wakeup clock other than RTCCLK/2 is not modelled");
                        }
                        wakeup.Limit = (store[RTC + 0x14] & 0xFFFF) + 1;
                        wakeup.Value = 0;
                        wakeup.Enabled = true;
                    }
                    else if((v & WUTE) == 0)
                    {
                        wakeup.Enabled = false;
                    }
                    ArmAlarms();
                    break;
                case 0x0C:
                    if((old & 0x80) != 0 && (v & 0x80) == 0)
                    {
                        if(store[RTC + 0x10] != 32767)
                        {
                            throw new ArgumentException("RTC prescalers other than 1 x 32768 are not modelled");
                        }
                        epoch = Calendar(); // leaving init mode restarts the prescaler
                        epochCount = Now();
                    }
                    rtcFlags &= v; // flags are cleared by writing 0
                    break;
            }
        }

        private DateTime Calendar() => epoch.AddSeconds((Now() - epochCount) / 32768);

        private void SetRtcFlags(uint flags)
        {
            var enabled = (store[RTC + 8] >> 4) & (ALRAF | ALRBF | WUTF); // each enable is 4 bits above its flag
            var rising = flags & ~rtcFlags & enabled;
            rtcFlags |= flags;
            if((rising & WUTF) != 0) exti |= 1u << 20;
            if((rising & (ALRAF | ALRBF)) != 0) exti |= 1u << 18;
            UpdateIrqs();
        }

        private void UpdateIrqs()
        {
            var active = exti & store[EXTI];
            RtcWakeupIRQ.Set((active & (1u << 20)) != 0);
            RtcAlarmIRQ.Set((active & (1u << 18)) != 0);
        }

        private void AlarmReached()
        {
            uint flags = 0;
            var now = count.Compare;
            if(now == next[0]) flags |= ALRAF;
            if(now == next[1]) flags |= ALRBF;
            SetRtcFlags(flags);
            ArmAlarms();
        }

        // Find when each enabled alarm next matches, and wait for the earlier one.
        private void ArmAlarms()
        {
            for(var i = 0; i < 2; i++)
            {
                next[i] = (store[RTC + 8] & (0x100u << i)) != 0 ? NextMatch(store[RTC + 0x1C + 4 * (uint)i], store[RTC + 0x44 + 4 * (uint)i]) : ulong.MaxValue;
            }
            count.Compare = Math.Min(Math.Min(next[0], next[1]), 0xFFFFFFFF);
        }

        private ulong NextMatch(uint alarm, uint subsecond)
        {
            var elapsed = Now() - epochCount;
            var second = elapsed / 32768;
            var phase = 32767 - (subsecond & 0x7FFF);
            if(second * 32768 + phase <= elapsed)
            {
                second++;
            }
            // A set mask bit means that the field is ignored.
            for(var tries = 0; tries < 32 * 86400; tries++, second++)
            {
                var t = epoch.AddSeconds(second);
                if(((alarm & 0x80) != 0 || t.Second == FromBcd(alarm & 0x7F))
                    && ((alarm & 0x8000) != 0 || t.Minute == FromBcd((alarm >> 8) & 0x7F))
                    && ((alarm & 0x800000) != 0 || t.Hour == FromBcd((alarm >> 16) & 0x3F))
                    && ((alarm & 0x80000000) != 0 || t.Day == FromBcd((alarm >> 24) & 0x3F)))
                {
                    return epochCount + second * 32768 + phase;
                }
            }
            return ulong.MaxValue;
        }

        private ulong Now()
        {
            if(machine.SystemBus.TryGetCurrentCPU(out var cpu))
            {
                cpu.SyncTime();
            }
            return count.Value;
        }

        private static uint Bcd(int v) => (uint)(v / 10 << 4 | v % 10);
        private static int FromBcd(uint v) => (int)((v >> 4) * 10 + (v & 0xF));

        private readonly IMachine machine;
        private readonly MappedMemory flash;
        private readonly RegisterFile store = new RegisterFile();
        private readonly ComparingTimer count;
        private readonly LimitTimer wakeup;
        private readonly ulong[] next = { ulong.MaxValue, ulong.MaxValue };
        private DateTime epoch;
        private ulong epochCount, readCount;
        private uint rtcFlags, exti, adcFlags, random;
        private int keys;

        private const uint ALRAF = 0x100, ALRBF = 0x200, WUTF = 0x400, WUTE = 0x400;
        private const uint RTC = 0x2800;
        private const uint USART2 = 0x4400;
        private const uint USART3 = 0x4800;
        private const uint PWR = 0x7000;
        private const uint LPUART1 = 0x8000;
        private const uint EXTI = 0x10400;
        private const uint USART1 = 0x13800;
        private const uint RCC = 0x21000;
        private const uint FLASH = 0x22000;
        private const uint GPIOA = 0x08000000;
        private const uint ADC = 0x10040000;
        private const uint RNG = 0x10060800;
    }
}
