import "@fontsource-variable/sofia-sans";
import "@fontsource-variable/sofia-sans-condensed";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { CustomerPage } from "./customer/CustomerPage";
import "./styles.css";
import "./customer/customer.css";

// /customer/<id> is the customer's own page; everything else is the world
const m = location.pathname.match(/^\/customer\/([^/]+)/);
createRoot(document.getElementById("root")!).render(m ? <CustomerPage customerId={decodeURIComponent(m[1])} /> : <App />);
