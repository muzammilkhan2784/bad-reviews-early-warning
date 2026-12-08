import { useEffect } from 'react';
import { Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { Footer, Masthead } from './components';
import { Alerts, Heatmap, Live, Overview, Product, Recalls, Timing } from './pages';

function ScrollToTop() {
  const { pathname } = useLocation();
  useEffect(() => { window.scrollTo(0, 0); }, [pathname]);
  return null;
}

export function App() {
  return <div className="shell">
    <a href="#main" className="skip-link">Skip to content</a>
    <ScrollToTop />
    <Masthead />
    <main id="main" className="wrap page">
      <Routes>
        <Route path="/" element={<Overview />} />
        <Route path="/heatmap" element={<Heatmap />} />
        <Route path="/timing" element={<Timing />} />
        <Route path="/alerts" element={<Alerts />} />
        <Route path="/products/:asin" element={<Product />} />
        <Route path="/live" element={<Live />} />
        <Route path="/recalls" element={<Recalls />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </main>
    <Footer />
  </div>;
}
