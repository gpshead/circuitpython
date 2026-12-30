// Sparse little-endian storage for peripheral registers, readable at any width.
using System;
using System.Collections.Generic;

namespace Antmicro.Renode.Peripherals.Miscellaneous
{
    public class RegisterFile
    {
        public uint this[uint address]
        {
            get => Load(address, 4);
            set => Save(address, value, 4);
        }

        public uint Load(uint address, int width)
        {
            uint v = 0;
            for(var i = 0; i < width; i++)
            {
                v |= (uint)Page(address + (uint)i)[(address + i) & 0x3FF] << (8 * i);
            }
            return v;
        }

        public void Save(uint address, uint value, int width)
        {
            for(var i = 0; i < width; i++)
            {
                Page(address + (uint)i)[(address + i) & 0x3FF] = (byte)(value >> (8 * i));
            }
        }

        public void Clear(uint address, int length)
        {
            for(var i = 0; i < length; i++)
            {
                Page(address + (uint)i)[(address + i) & 0x3FF] = 0;
            }
        }

        public void Clear() => pages.Clear();

        // Pick a sub-word out of a 32-bit register value.
        public static uint Part(uint value, uint address, int width)
        {
            value >>= (int)(8 * (address & 3));
            return width == 1 ? value & 0xFF : width == 2 ? value & 0xFFFF : value;
        }

        private byte[] Page(uint address)
        {
            if(!pages.TryGetValue(address >> 10, out var page))
            {
                pages[address >> 10] = page = new byte[0x400];
            }
            return page;
        }

        private readonly Dictionary<uint, byte[]> pages = new Dictionary<uint, byte[]>();
    }
}
