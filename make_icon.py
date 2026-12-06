"""Generate the app icon with only Python's standard library."""
import struct
import zlib
from pathlib import Path

def inside(x, y, points):
    hit = False
    j = len(points) - 1
    for i in range(len(points)):
        a, b = points[i], points[j]
        if (a[1] > y) != (b[1] > y) and x < (b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0]:
            hit = not hit
        j = i
    return hit

def png(size):
    pixels = bytearray()
    m = [(54,176),(54,78),(69,78),(96,115),(123,78),(138,78),(138,176),(123,176),(123,105),(96,143),(69,105),(69,176)]
    play = [(158,78),(158,178),(214,128)]
    for y in range(size):
        pixels.append(0)
        for x in range(size):
            xx, yy = (x+.5)*256/size, (y+.5)*256/size
            dx,dy = max(62-xx,0,xx-194), max(62-yy,0,yy-194)
            c = (16,22,34,255) if dx*dx+dy*dy < 54*54 else (0,0,0,0)
            if inside(xx,yy,m): c=(197,186,255,255)
            if inside(xx,yy,play): c=(139,122,249,255)
            pixels.extend(c)
    def chunk(kind,data):
        return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',size,size,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(bytes(pixels)))+chunk(b'IEND',b'')

def make_icon(path):
    sizes=[16,32,48,64,128,256]
    images=[png(n) for n in sizes]
    offset=6+16*len(images)
    header=bytearray(struct.pack('<HHH',0,1,len(images)))
    for size,data in zip(sizes,images):
        header.extend(struct.pack('<BBBBHHII',size%256,size%256,0,0,1,32,len(data),offset))
        offset+=len(data)
    Path(path).write_bytes(bytes(header)+b''.join(images))

if __name__ == '__main__':
    make_icon(Path(__file__).with_name('macro_studio.ico'))
