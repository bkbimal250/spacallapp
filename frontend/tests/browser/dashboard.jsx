import React from 'react';
import { createRoot } from 'react-dom/client';
import '../../src/index.css';
import InternalAPI from '../../src/modules/internal-api/InternalAPI';

createRoot(document.getElementById('root')).render(<InternalAPI />);
