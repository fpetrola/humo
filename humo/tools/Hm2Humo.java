// Conversor minimo: Humo sin [run]{ }, sin llaves en los argumentos y con #declare/var simplificados.
// Uso: java tools/Hm2Humo.java tests/t2/humo-sprites.hm tools/oop-runtime.humo > programa.humo

import java.nio.file.*;

public class Hm2Humo {
  public static void main(String[] a) throws Exception {
    StringBuilder out = new StringBuilder(Files.readString(Path.of(a[1])));
    for (String l : Files.readAllLines(Path.of(a[0]))) {
      if (!l.contains("[run]") && !l.contains("<"))
        l = l.replaceAll("//.*", "")
             .replaceAll("^#declare (\\w+)", "#declare {$1};")
             .replaceAll("var (\\w+) = new (\\w+)", "[run]{ var {$1} = new $2 }")
             .replaceAll("(\\w+\\.\\w+)\\(([^)]*)\\)", "[run]{ $1 ({$2}) }")
             .replaceAll(", *", "}, {");
      out.append(l).append('\n');
    }
    System.out.print(out);
  }
}
