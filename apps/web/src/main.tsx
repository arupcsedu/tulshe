import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import './styles.css';
try{document.documentElement.dataset.textSize=localStorage.getItem('tulshe:text-size')==='large'?'large':'standard';}catch{}
createRoot(document.getElementById('root')!).render(<React.StrictMode><App/></React.StrictMode>);
