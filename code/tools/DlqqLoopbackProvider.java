import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import sun.net.httpserver.DefaultHttpServerProvider;

/**
 * Only loaded in the WebUI-owned MCP JVM. The server's public HTTP constructor
 * requests a wildcard listener and has no --host flag. Bind atomically to an
 * unused IPv4 loopback port instead. HttpTransport reports the assigned port.
 */
public final class DlqqLoopbackProvider extends DefaultHttpServerProvider {
    @Override
    public HttpServer createHttpServer(InetSocketAddress address, int backlog) throws IOException {
        InetSocketAddress local = new InetSocketAddress(InetAddress.getByName("127.0.0.1"), 0);
        return super.createHttpServer(local, backlog);
    }
}
