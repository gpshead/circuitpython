// Just enough of a SAMD21 for unmodified CircuitPython firmware to boot and run Python.
//
// Renode supplies the Cortex-M0+ core, NVIC, SysTick, flash and RAM. This one peripheral covers
// the bus from 0x40000000 to 0x4200FFFF and models only what the firmware waits on or uses:
//   - clocks are always ready, synchronization is instant;
//   - the RTC counts at 16384 Hz, its compare and 1024 Hz event reach the NVIC through EVSYS;
//   - NVMCTRL erases and programs flash instantly;
//   - DMA between memory and a SERCOM in SPI mode completes instantly;
//   - an SPI NOR flash chip (GD25Q16C) answers on every SERCOM while its CS pin is low;
//   - the ADC always has a conversion ready.
// Everything else is plain storage. No USB host is attached.
using System;
using System.IO;
using System.Collections.Generic;
using Antmicro.Renode.Core;
using Antmicro.Renode.Logging;
using Antmicro.Renode.Peripherals.Bus;
using Antmicro.Renode.Peripherals.CPU;
using Antmicro.Renode.Peripherals.Memory;
using Antmicro.Renode.Peripherals.Timers;
using Antmicro.Renode.Time;

namespace Antmicro.Renode.Peripherals.Miscellaneous
{
    public class Samd21Soc : IBytePeripheral, IWordPeripheral, IDoubleWordPeripheral, IKnownSize
    {
        public Samd21Soc(IMachine machine, MappedMemory flash, int csPin = -1)
        {
            this.machine = machine;
            this.flash = flash;
            this.csPin = csPin;
            RtcIRQ = new GPIO();
            EvsysIRQ = new GPIO();
            count = new ComparingTimer(machine.ClockSource, 16384, this, "rtc", limit: 0xFFFFFFFF, direction: Direction.Ascending, enabled: false, workMode: WorkMode.Periodic, eventEnabled: true, compare: 0xFFFFFFFF);
            count.CompareReached += () => { rtcFlags |= 1; UpdateRtc(); };
            tick = new LimitTimer(machine.ClockSource, 1024, this, "per2", limit: 1, direction: Direction.Ascending, enabled: false, workMode: WorkMode.Periodic, eventEnabled: true);
            tick.LimitReached += TickEvent;
            spiFlash = new byte[2 * 1024 * 1024];
            Reset();
        }

        public void Reset()
        {
            store.Clear();
            count.Reset();
            tick.Reset();
            count.Enabled = false;
            tick.Enabled = false;
            rtcFlags = rtcEnable = 0;
            evFlags = evEnable = 0;
            Array.Clear(evChannel, 0, evChannel.Length);
            Array.Clear(clkCtrl, 0, clkCtrl.Length);
            Array.Clear(genCtrl, 0, genCtrl.Length);
            Array.Clear(genDiv, 0, genDiv.Length);
            for(var i = 0; i < channels.Length; i++)
            {
                channels[i] = new Channel();
            }
            foreach(var q in rx)
            {
                q.Clear();
            }
            RtcIRQ.Unset();
            EvsysIRQ.Unset();
        }

        public void LoadSpiFlash(string path)
        {
            Array.Fill(spiFlash, (byte)0xFF);
            if(File.Exists(path))
            {
                var data = File.ReadAllBytes(path);
                Array.Copy(data, spiFlash, Math.Min(data.Length, spiFlash.Length));
            }
        }

        public void SaveSpiFlash(string path)
        {
            File.WriteAllBytes(path, spiFlash);
        }

        public uint ReadDoubleWord(long offset) => Read((uint)offset, 4);
        public ushort ReadWord(long offset) => (ushort)Read((uint)offset, 2);
        public byte ReadByte(long offset) => (byte)Read((uint)offset, 1);
        public void WriteDoubleWord(long offset, uint value) => Write((uint)offset, value, 4);
        public void WriteWord(long offset, ushort value) => Write((uint)offset, value, 2);
        public void WriteByte(long offset, byte value) => Write((uint)offset, value, 1);

        public GPIO RtcIRQ { get; }
        public GPIO EvsysIRQ { get; }
        public long Size => 0x2010000;

        private uint Read(uint a, int width)
        {
            var reg = a & 0x3FF;
            switch(a & ~0x3FFu)
            {
                case PM:
                    if(reg == 0x36) return 1;             // INTFLAG.CKRDY
                    if(reg == 0x38) return 1;             // RCAUSE = power-on reset
                    break;
                case SYSCTRL:
                    if((reg & ~3u) == 0x0C) return RegisterFile.Part(0x000180DFu | 0x0B00u, reg, width); // PCLKSR: every oscillator ready, no brownout
                    if(reg == 0x50) return 3;             // DPLLSTATUS: locked, ready
                    break;
                case GCLK:
                    if(reg == 0x01) return 0;
                    if(reg == 0x02) return RegisterFile.Part(clkCtrl[store.Load(GCLK + 2, 1) & 0x3F], 0, width);
                    if(reg == 0x04) return RegisterFile.Part(genCtrl[store.Load(GCLK + 4, 1) & 0xF], 0, width);
                    if(reg == 0x08) return RegisterFile.Part(genDiv[store.Load(GCLK + 8, 1) & 0xF], 0, width);
                    break;
                case RTC:
                    return ReadBytes(a, width, RtcRead);
                case NVMCTRL:
                    if(reg == 0x08) return 0x00031000;    // PARAM: 4096 pages of 64 bytes
                    if(reg == 0x14) return 1;             // INTFLAG.READY
                    if(reg == 0x18) return 0;             // STATUS
                    if(reg == 0x20) return 0xFFFF;        // LOCK: no region locked
                    break;
                case PORT:
                    if((reg & 0x7F) == 0x20) return store[PORT + (reg & 0x80) + 0x10]; // IN follows OUT
                    if((reg & 0x7F) < 0x10) return store[PORT + (reg & 0x80)];
                    if((reg & 0x7F) < 0x20) return store[PORT + (reg & 0x80) + 0x10];
                    break;
                case DMAC:
                    return ReadBytes(a, width, DmaRead);
                case EVSYS:
                    if(reg == 0x04) return RegisterFile.Part(evChannel[store.Load(EVSYS + 4, 1) & 0xF], 0, width);
                    if(reg == 0x0C) return 0x000F00FF;    // CHSTATUS: users ready, no channel busy
                    if(reg == 0x10 || reg == 0x14) return evEnable;
                    if(reg == 0x18) return evFlags;
                    break;
                case USB:
                    if(reg == 0x02) { var busy = usbReset; usbReset = false; return busy ? 1u : 0u; }
                    break;
                case ADC:
                    if(reg == 0x18) return 1;             // INTFLAG.RESRDY
                    if(reg == 0x19) return 0;
                    if(reg == 0x1A) return 0x7A3;         // RESULT: a fixed reading
                    break;
            }
            if(a >= SERCOM0 && a < SERCOM0 + 6 * 0x400)
            {
                var n = (a - SERCOM0) / 0x400;
                if(reg == 0x18) return 3u | (rx[n].Count > 0 ? 4u : 0u);
                if(reg == 0x1A || reg == 0x1C) return 0;
                if(reg == 0x28) return rx[n].Count > 0 ? rx[n].Dequeue() : 0u;
            }
            return store.Load(a, width);
        }

        private void Write(uint a, uint v, int width)
        {
            var reg = a & 0x3FF;
            switch(a & ~0x3FFu)
            {
                case GCLK:
                    if(reg == 0x02) { store.Save(GCLK + 2, v, 1); if(width > 1) clkCtrl[v & 0x3F] = v; return; }
                    if(reg == 0x04) { store.Save(GCLK + 4, v, 1); if(width > 1) genCtrl[v & 0xF] = v; return; }
                    if(reg == 0x08) { store.Save(GCLK + 8, v, 1); if(width > 1) genDiv[v & 0xF] = v; return; }
                    break;
                case RTC:
                    RtcWrite(reg, v, width);
                    return;
                case NVMCTRL:
                    if(reg == 0x00) { NvmCommand(v & 0x7F); return; }
                    break;
                case PORT:
                    PortWrite(reg, v, width);
                    return;
                case DMAC:
                    DmaWrite(reg, v, width);
                    return;
                case EVSYS:
                    switch(reg)
                    {
                        case 0x00:
                            if((v & 1) != 0) { Array.Clear(evChannel, 0, evChannel.Length); evFlags = evEnable = 0; UpdateEvsys(); }
                            return;
                        case 0x04:
                            store.Save(EVSYS + 4, v, 1);
                            if(width > 1) evChannel[v & 0xF] = v;
                            return;
                        case 0x10: evEnable &= ~v; UpdateEvsys(); return;
                        case 0x14: evEnable |= v; UpdateEvsys(); return;
                        case 0x18: evFlags &= ~v; UpdateEvsys(); return;
                    }
                    break;
            }
            if(a >= SERCOM0 && a < SERCOM0 + 6 * 0x400)
            {
                var n = (a - SERCOM0) / 0x400;
                if(reg == 0x18 || reg == 0x1A) return;
                if(reg == 0x28) { if(rx[n].Count < 2) rx[n].Enqueue(SpiExchange((byte)v)); else SpiExchange((byte)v); return; }
            }
            if(a == USB && (v & 1) != 0)
            {
                usbReset = true; // TinyUSB waits to see SYNCBUSY.SWRST go high, then low
            }
            // Bit 0 of the first register is a self-clearing software reset in most peripherals.
            if(reg == 0 && (v & 1) != 0 && (a >= 0x02000000 || a == USB || a == EIC))
            {
                store.Clear(a, 0x100);
                return;
            }
            store.Save(a, v, width);
        }

        private byte RtcRead(uint a)
        {
            switch(a & 0x3FF)
            {
                case 0x06: case 0x07: return rtcEnable;
                case 0x08: return rtcFlags;
                case 0x0A: return 0;
                case 0x10: SyncTime(); latched = (uint)count.Value; return (byte)latched;
                case 0x11: return (byte)(latched >> 8);
                case 0x12: return (byte)(latched >> 16);
                case 0x13: return (byte)(latched >> 24);
            }
            return (byte)store.Load(a, 1);
        }

        private void RtcWrite(uint reg, uint v, int width)
        {
            switch(reg)
            {
                case 0x00:
                    if((v & 1) != 0)
                    {
                        store.Clear(RTC, 0x40);
                        count.Enabled = tick.Enabled = false;
                        count.Value = 0;
                        rtcFlags = rtcEnable = 0;
                        UpdateRtc();
                        return;
                    }
                    store.Save(RTC, v, width);
                    if((v & 2) != 0 && !count.Enabled)
                    {
                        count.Enabled = tick.Enabled = true;
                    }
                    return;
                case 0x06: rtcEnable &= (byte)~v; UpdateRtc(); return;
                case 0x07: rtcEnable |= (byte)v; UpdateRtc(); return;
                case 0x08: rtcFlags &= (byte)~v; UpdateRtc(); return;
                case 0x10: count.Value = v; return;
                case 0x18: SyncTime(); count.Compare = v; break;
            }
            store.Save(RTC + reg, v, width);
        }

        private void TickEvent()
        {
            const uint GeneratorRtcPer2 = 6;
            for(var i = 0; i < evChannel.Length; i++)
            {
                if(((evChannel[i] >> 16) & 0x7F) == GeneratorRtcPer2)
                {
                    evFlags |= i < 8 ? 1u << (8 + i) : 1u << (24 + i - 8);
                    UpdateEvsys();
                }
            }
        }

        private void UpdateRtc() => RtcIRQ.Set((rtcFlags & rtcEnable) != 0);
        private void UpdateEvsys() => EvsysIRQ.Set((evFlags & evEnable) != 0);

        private void NvmCommand(uint command)
        {
            var address = (store[NVMCTRL + 0x1C] & 0x3FFFFF) * 2;
            if(command == 0x02) // erase row
            {
                var ones = new byte[256];
                Array.Fill(ones, (byte)0xFF);
                flash.WriteBytes(address & ~0xFFu, ones, 0, 256);
            }
            // Page writes need no action: the store to flash already went to memory.
        }

        private void PortWrite(uint reg, uint v, int width)
        {
            var group = PORT + (reg & 0x80);
            var r = reg & 0x7F;
            if(width == 4 && r < 0x20)
            {
                var target = group + (r & 0x10);
                switch(r & 0xF)
                {
                    case 0x0: store[target] = v; break;
                    case 0x4: store[target] &= ~v; break;
                    case 0x8: store[target] |= v; break;
                    case 0xC: store[target] ^= v; break;
                }
                if(csPin >= 0)
                {
                    var high = ((store[PORT + (uint)(csPin / 32) * 0x80 + 0x10] >> (csPin % 32)) & 1) != 0;
                    if(high && !csHigh)
                    {
                        SpiDeselect();
                    }
                    csHigh = high;
                }
                return;
            }
            store.Save(PORT + reg, v, width);
        }

        private byte DmaRead(uint a)
        {
            var c = channels[store.Load(DMAC + 0x3F, 1) & 0xF];
            switch(a & 0x3FF)
            {
                case 0x40: return c.CtrlA;
                case 0x44: return (byte)c.CtrlB;
                case 0x45: return (byte)(c.CtrlB >> 8);
                case 0x46: return (byte)(c.CtrlB >> 16);
                case 0x47: return (byte)(c.CtrlB >> 24);
                case 0x4C: case 0x4D: return c.IntEnable;
                case 0x4E: return c.IntFlag;
                case 0x4F: return 0;
            }
            return (byte)store.Load(a, 1);
        }

        private void DmaWrite(uint reg, uint v, int width)
        {
            var c = channels[store.Load(DMAC + 0x3F, 1) & 0xF];
            switch(reg)
            {
                case 0x00:
                    if((v & 1) != 0) { store.Clear(DMAC, 0x50); for(var i = 0; i < channels.Length; i++) channels[i] = new Channel(); return; }
                    break;
                case 0x40:
                    if((v & 1) != 0) { channels[store.Load(DMAC + 0x3F, 1) & 0xF] = new Channel(); return; }
                    c.CtrlA = (byte)v;
                    if((v & 2) != 0) RunDma(c);
                    return;
                case 0x44: c.CtrlB = v; return;
                case 0x4C: c.IntEnable &= (byte)~v; return;
                case 0x4D: c.IntEnable |= (byte)v; return;
                case 0x4E: c.IntFlag &= (byte)~v; return;
            }
            store.Save(DMAC + reg, v, width);
        }

        // The firmware enables the receive channel first and the transmit channel second, and
        // the transmit channel clocks the bus, so the whole transfer runs on the second enable.
        private void RunDma(Channel c)
        {
            var trigger = (c.CtrlB >> 8) & 0x3F;
            if(trigger < 1 || trigger > 12)
            {
                return;
            }
            if((trigger & 1) != 0)
            {
                return; // receive: waits for its transmit partner
            }
            Channel partner = null;
            foreach(var other in channels)
            {
                if((other.CtrlA & 2) != 0 && ((other.CtrlB >> 8) & 0x3F) == trigger - 1)
                {
                    partner = other;
                }
            }
            var bus = machine.SystemBus;
            Descriptor(c, out var src, out var dst, out var beats, out var srcInc, out _);
            uint rsrc = 0, rdst = 0, rbeats = 0;
            var rdstInc = false;
            if(partner != null)
            {
                Descriptor(partner, out rsrc, out rdst, out rbeats, out _, out rdstInc);
            }
            for(uint i = 0; i < beats; i++)
            {
                var value = SpiExchange(bus.ReadByte(srcInc ? src - beats + i : src));
                if(partner != null && i < rbeats)
                {
                    bus.WriteByte(rdstInc ? rdst - rbeats + i : rdst, value);
                }
            }
            if(partner == null)
            {
                var q = rx[(trigger - 2) / 2];
                q.Clear();
                q.Enqueue(0xFF);
            }
            Finish(c);
            if(partner != null)
            {
                Finish(partner);
            }
        }

        private void Descriptor(Channel c, out uint src, out uint dst, out uint beats, out bool srcInc, out bool dstInc)
        {
            var bus = machine.SystemBus;
            var at = store[DMAC + 0x34] + 16u * (uint)Array.IndexOf(channels, c);
            var btctrl = bus.ReadWord(at);
            beats = bus.ReadWord(at + 2);
            src = bus.ReadDoubleWord(at + 4);
            dst = bus.ReadDoubleWord(at + 8);
            srcInc = (btctrl & 0x400) != 0;
            dstInc = (btctrl & 0x800) != 0;
        }

        private void Finish(Channel c)
        {
            c.CtrlA &= 0xFD;
            c.IntFlag |= 2; // TCMPL
        }

        private byte SpiExchange(byte value)
        {
            if(csPin < 0 || csHigh)
            {
                return 0xFF;
            }
            byte result = 0xFF;
            if(spiIndex == 0)
            {
                spiCommand = value;
                spiAddress = 0;
                if(value == 0x06) writeEnabled = true;
                if(value == 0x04) writeEnabled = false;
            }
            else if(spiCommand == 0x9F)
            {
                result = spiIndex == 1 ? (byte)0xC8 : spiIndex == 2 ? (byte)0x40 : (byte)0x15;
            }
            else if(spiCommand == 0x05)
            {
                result = (byte)(writeEnabled ? 2 : 0);
            }
            else if(spiCommand == 0x35)
            {
                result = 2;
            }
            else if(spiCommand == 0x03 || spiCommand == 0x0B || spiCommand == 0x02 || spiCommand == 0x20)
            {
                var data = spiCommand == 0x0B ? 5 : 4;
                if(spiIndex <= 3)
                {
                    spiAddress = (spiAddress << 8) | value;
                }
                else if(spiIndex >= data)
                {
                    var at = (int)((spiAddress + (uint)(spiIndex - data)) % (uint)spiFlash.Length);
                    if(spiCommand == 0x02)
                    {
                        spiFlash[at] &= value;
                    }
                    else
                    {
                        result = spiFlash[at];
                    }
                }
            }
            spiIndex++;
            return result;
        }

        private void SpiDeselect()
        {
            if(spiCommand == 0x20 && spiIndex >= 4)
            {
                Array.Fill(spiFlash, (byte)0xFF, (int)(spiAddress & ~0xFFFu), 0x1000);
            }
            if(spiCommand == 0x20 || spiCommand == 0x02 || spiCommand == 0x01)
            {
                writeEnabled = false;
            }
            spiIndex = 0;
        }

        private void SyncTime()
        {
            if(machine.SystemBus.TryGetCurrentCPU(out var cpu))
            {
                cpu.SyncTime();
            }
        }

        private static uint ReadBytes(uint a, int width, Func<uint, byte> read)
        {
            uint v = 0;
            for(var i = 0; i < width; i++)
            {
                v |= (uint)read(a + (uint)i) << (8 * i);
            }
            return v;
        }

        private class Channel
        {
            public byte CtrlA;
            public uint CtrlB;
            public byte IntEnable;
            public byte IntFlag;
        }

        private readonly IMachine machine;
        private readonly MappedMemory flash;
        private readonly int csPin;
        private readonly byte[] spiFlash;
        private readonly RegisterFile store = new RegisterFile();
        private readonly ComparingTimer count;
        private readonly LimitTimer tick;
        private readonly uint[] evChannel = new uint[16];
        private readonly uint[] clkCtrl = new uint[64];
        private readonly uint[] genCtrl = new uint[16];
        private readonly uint[] genDiv = new uint[16];
        private readonly Channel[] channels = new Channel[16];
        private readonly Queue<byte>[] rx = { new Queue<byte>(), new Queue<byte>(), new Queue<byte>(), new Queue<byte>(), new Queue<byte>(), new Queue<byte>() };
        private byte rtcFlags, rtcEnable;
        private uint evFlags, evEnable, latched;
        private bool csHigh = true, writeEnabled, usbReset;
        private int spiIndex;
        private byte spiCommand;
        private uint spiAddress;

        private const uint PM = 0x400;
        private const uint SYSCTRL = 0x800;
        private const uint GCLK = 0xC00;
        private const uint RTC = 0x1400;
        private const uint EIC = 0x1800;
        private const uint NVMCTRL = 0x01004000;
        private const uint PORT = 0x01004400;
        private const uint DMAC = 0x01004800;
        private const uint USB = 0x01005000;
        private const uint EVSYS = 0x02000400;
        private const uint SERCOM0 = 0x02000800;
        private const uint ADC = 0x02004000;
    }
}
