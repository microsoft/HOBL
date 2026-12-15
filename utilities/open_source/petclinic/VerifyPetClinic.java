// Copyright (c) Microsoft. All rights reserved.
// Licensed under the MIT license. See LICENSE file in the project root for full license information.

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;
import java.util.Properties;
import javax.xml.parsers.DocumentBuilderFactory;
import org.w3c.dom.Element;

// Compiled once in prep. Inspect the existing Surefire reports outside the timed Maven goals.
public class VerifyPetClinic {
    private static void require(boolean valid, String message) {
        if (!valid) throw new IllegalStateException(" ERROR - " + message);
    }

    public static void main(String[] args) throws Exception {
        var pins = new Properties();
        try (var stream = VerifyPetClinic.class.getResourceAsStream("baseline.properties")) {
            pins.load(stream);
        }
        String home = System.getProperty("java.home");
        String maven = Files.readString(Path.of(args[0]));
        require("Microsoft".equals(System.getProperty("java.vendor"))
                && pins.getProperty("jdk_runtime").equals(System.getProperty("java.runtime.version"))
                && Files.isSameFile(Path.of(home), Path.of(System.getenv("JAVA_HOME")))
                && maven.contains("Apache Maven " + pins.getProperty("maven") + " (")
                && maven.lines().anyMatch(line -> line.endsWith("vendor: Microsoft, runtime: " + home)),
                "Unexpected Maven or JDK in " + args[0]);

        var factory = DocumentBuilderFactory.newInstance();
        factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
        var parser = factory.newDocumentBuilder();
        var cases = new ArrayList<String>();
        try (var files = Files.newDirectoryStream(Path.of("target", "surefire-reports"), "TEST-*.xml")) {
            for (Path file : files) {
                var suite = parser.parse(file.toFile());
                var properties = suite.getElementsByTagName("property");
                var fork = new Properties();
                for (int i = 0; i < properties.getLength(); i++) {
                    var p = (Element) properties.item(i);
                    fork.setProperty(p.getAttribute("name"), p.getAttribute("value"));
                }
                for (var key : List.of("java.home", "java.vendor", "java.runtime.version", "os.arch")) {
                    require(System.getProperty(key).equals(fork.getProperty(key)), "Wrong Surefire " + key + " in " + file);
                }
                var tests = suite.getElementsByTagName("testcase");
                for (int i = 0; i < tests.getLength(); i++) {
                    var test = (Element) tests.item(i);
                    require(test.getElementsByTagName("failure").getLength() == 0
                            && test.getElementsByTagName("error").getLength() == 0, "Failed test in " + file);
                    String status = test.getElementsByTagName("skipped").getLength() == 0 ? "PASS" : "SKIP";
                    cases.add(status + "\t" + test.getAttribute("classname") + "\t" + test.getAttribute("name"));
                }
            }
        }

        // Surefire can enumerate the same suites in different orders on the two filesystems.
        cases.sort(null);
        String inventory = String.join("\n", cases) + "\n";
        Files.writeString(Path.of(args[1]), inventory);
        byte[] digest = MessageDigest.getInstance("SHA-256").digest(inventory.getBytes(StandardCharsets.UTF_8));
        String hash = HexFormat.of().formatHex(digest);
        require(hash.equals(pins.getProperty("tests_sha256")),
                "Test inventory differs from the baseline. See " + args[1] + " (SHA-256 " + hash + ")");
        Path jacoco = Path.of("target", "jacoco.exec");
        require(Files.isRegularFile(jacoco) && Files.size(jacoco) > 0, "Missing JaCoCo execution data");
        System.out.println("Verified PetClinic: Maven " + pins.getProperty("maven") + ", Microsoft JDK "
                + pins.getProperty("jdk_runtime") + ", test inventory SHA-256 " + hash);
    }
}
