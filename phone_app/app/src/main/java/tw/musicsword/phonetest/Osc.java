package tw.musicsword.phonetest;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

/** 極簡 OSC 1.0 編碼／解碼：只支援 int32、float32、string（加上解碼 bundle）。 */
final class Osc {
    private Osc() {}

    static final class Message {
        final String address;
        final Object[] args;
        Message(String address, Object[] args) { this.address = address; this.args = args; }

        float floatArg(int i, float fallback) {
            if (i >= args.length || !(args[i] instanceof Number)) return fallback;
            return ((Number) args[i]).floatValue();
        }
    }

    /** Integer → 'i'，String → 's'，其他 Number → 'f'。 */
    static byte[] msg(String address, Object... args) {
        ByteArrayOutputStream o = new ByteArrayOutputStream(64);
        writeString(o, address);
        StringBuilder tags = new StringBuilder(",");
        for (Object a : args) tags.append(a instanceof Integer ? 'i' : a instanceof String ? 's' : 'f');
        writeString(o, tags.toString());
        for (Object a : args) {
            if (a instanceof Integer) writeInt(o, (Integer) a);
            else if (a instanceof String) writeString(o, (String) a);
            else writeInt(o, Float.floatToIntBits(((Number) a).floatValue()));
        }
        return o.toByteArray();
    }

    private static void writeString(ByteArrayOutputStream o, String s) {
        byte[] b = s.getBytes(StandardCharsets.UTF_8);
        o.write(b, 0, b.length);
        int pad = 4 - (b.length % 4); // 至少補一個 \0
        for (int i = 0; i < pad; i++) o.write(0);
    }

    private static void writeInt(ByteArrayOutputStream o, int v) {
        o.write(v >>> 24); o.write(v >>> 16); o.write(v >>> 8); o.write(v);
    }

    /** 解析一個封包；格式不對就回傳空清單，不丟例外。 */
    static List<Message> parse(byte[] data, int offset, int length) {
        List<Message> out = new ArrayList<>();
        try {
            parseInto(ByteBuffer.wrap(data, offset, length).slice(), out);
        } catch (RuntimeException ignored) {
            // 壞封包直接丟掉
        }
        return out;
    }

    private static void parseInto(ByteBuffer b, List<Message> out) {
        String address = readString(b);
        if (address.equals("#bundle")) {
            b.getLong(); // time tag
            while (b.remaining() >= 4) {
                int size = b.getInt();
                ByteBuffer elem = b.slice();
                elem.limit(size);
                parseInto(elem, out);
                b.position(b.position() + size);
            }
            return;
        }
        String tags = b.hasRemaining() ? readString(b) : ",";
        List<Object> args = new ArrayList<>();
        for (int i = 1; i < tags.length(); i++) {
            switch (tags.charAt(i)) {
                case 'i': args.add(b.getInt()); break;
                case 'f': args.add(b.getFloat()); break;
                case 'd': args.add((float) b.getDouble()); break;
                case 'h': args.add((int) b.getLong()); break;
                case 's': args.add(readString(b)); break;
                case 'T': args.add(1); break;
                case 'F': args.add(0); break;
                default: break; // 不認得的型別：略過
            }
        }
        out.add(new Message(address, args.toArray()));
    }

    private static String readString(ByteBuffer b) {
        int start = b.position();
        int end = start;
        while (b.get(end) != 0) end++;
        byte[] s = new byte[end - start];
        b.get(s);
        b.position(start + ((end - start) / 4 + 1) * 4);
        return new String(s, StandardCharsets.UTF_8);
    }
}
