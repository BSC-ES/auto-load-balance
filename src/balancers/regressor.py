class RegressorLoadBalancer:
    def regressor_lb(self) -> bool:
        import numpy as np
        import pandas as pd
        from sklearn.ensemble import RandomForestRegressor
        from sklearn.preprocessing import StandardScaler
        from xgboost import XGBRegressor
        import glob

        DATASET = f"{self.root_dir}/auto_lb_workflow/out/simulation_data.csv"
        TARGET_VARIABLES = ["cpl_cost", "chsy", "sypd"]
        WEIGHTS = {
            "cpl_cost": 1.0,
            "chsy": 1.0,
            "sypd": -1.0    # Negative for sypd (maximize)
            } 
        MAX_NPROC = 18 * 112
        MIN_NPROC = 17 * 112
        # PREDICTOR = "rf"
        PREDICTOR = "xgboost"
        OPTIMIZATION_METHOD = "random_search"

        # Create the dataset
        def extract_data_from_logs():
            # Find all table.csv files
            log_pattern = f"{self.root_dir}/auto_lb_workflow/out/logs/load_balance/lucia_logs_*_*_*/lucia_lite_results/table.csv"
            csv_files = glob.glob(log_pattern)
            
            all_data = []
    
            for file_path in csv_files:
                try:
                    # Read the CSV file
                    df = pd.read_csv(file_path)
                    
                    # Get rows for components (exclude 'Coupled')
                    comp_df = df[df['component_name'].str.startswith('COMP')]
                    coupled_df = df[df['component_name'] == 'Coupled']
                    
                    if comp_df.empty or coupled_df.empty:
                        continue
                        
                    # Extract nprocs for all COMP rows
                    row_data = {}
                    for _, row in comp_df.iterrows():
                        comp_name = row['component_name'].lower()
                        row_data[f"nproc_{comp_name}"] = row['nproc']
                    
                    # Add target variables from Coupled row
                    for target in TARGET_VARIABLES:
                        row_data[target] = coupled_df[target].iloc[0]
                    
                    all_data.append(row_data)
                    
                except Exception as e:
                    print(f"Error processing {file_path}: {e}")
                    continue
            
            # Create final dataframe
            result_df = pd.DataFrame(all_data)
            result_df.to_csv(DATASET, index=False)
            
        extract_data_from_logs()

        # Load the dataset and Handle Duplicates by Averaging to reduce model confusion
        data = pd.read_csv(DATASET)
        data = data.groupby(["nproc_comp1", "nproc_comp2", "nproc_comp3"]).mean().reset_index()

        # Verify columns
        expected_columns = ["nproc_comp1", "nproc_comp2", "nproc_comp3", "cpl_cost", "chsy", "sypd"]
        if not all(col in data.columns for col in expected_columns):
            raise ValueError(f"Dataset missing required columns. Found: {data.columns}, Expected: {expected_columns}")

        X = data[["nproc_comp1", "nproc_comp2", "nproc_comp3"]].values
        y = {target: data[target].values for target in TARGET_VARIABLES}

        # Apply standardization to the targets to normalize their scales
        y_scalers = {}  # Store scalers for each target
        y_scaled = {}   # Store scaled response variables
        for target in TARGET_VARIABLES:
            scaler = StandardScaler()
            y_scaled[target] = scaler.fit_transform(y[target].reshape(-1, 1)).ravel()  # Standardize and flatten
            y_scalers[target] = scaler  # Save scaler for inverse transformation

        # Scale/standardize features
        scaler = StandardScaler()
        if X.shape[1] != 3:
            raise ValueError(f"Expected X to have 3 features, got {X.shape[1]}")
        X_scaled = scaler.fit_transform(X)

        # Predictor Factory
        predictors = {}
        match PREDICTOR:
            case "rf":
                for target in TARGET_VARIABLES:
                    predictor = RandomForestRegressor(
                    n_estimators=1000,
                    max_depth=15,
                    # verbose=1,
                    # min_samples_leaf=1,
                    # random_state=42
                    )
                predictor.fit(X_scaled, y_scaled[target])  # MODIFIED: Use scaled y
                predictors[target] = predictor
            
            case "xgboost":
                for target in TARGET_VARIABLES:
                    predictor = XGBRegressor(
                        # n_estimators=50,           # Fewer trees to prevent overfitting
                        # max_depth=15,              # Shallow trees for small dataset
                        # learning_rate=0.1,        # Moderate learning rate
                        # subsample=0.8,            # Use 80% of data per tree
                        # colsample_bytree=0.8,     # Use 80% of features per tree
                        # # random_state=42,          # For reproducibility
                        # objective='reg:squarederror'  # For regression

                        n_estimators=10,           # Fewer trees to prevent overfitting
                        max_depth=4,              # Shallow trees for small dataset
                        learning_rate=0.25,        # Moderate learning rate
                        subsample=0.8,            # Use 80% of data per tree
                        colsample_bytree=0.8,     # Use 80% of features per tree
                        objective='reg:squarederror'  # For regression

                        # n_estimators=1,
                        # max_depth=2,
                        # learning_rate=4,
                        # subsample=0.1,
                        # colsample_bytree=0.1,
                        # objective='reg:squarederror'
                        )
                    predictor.fit(X_scaled, y_scaled[target])
                    predictors[target] = predictor
            
            case _:
                raise ValueError(f"Unsupported predictor type: {PREDICTOR}")

        # Optimization Factory
        match OPTIMIZATION_METHOD:
            case "random_search":
                n_samples = 20000
                X_sample = np.zeros((n_samples, 3), dtype=int)
                ranges = [
                    (int(min(X[:,0])*.5), int(max(X[:,0])*2)),  # nproc_comp1
                    (int(min(X[:,1])*.5), int(max(X[:,1])*2)),   # nproc_comp2
                    (int(min(X[:,2])*.5), int(max(X[:,2])*2))    # nproc_comp3
                ]
                for i in range(n_samples):
                    valid = False
                    while not valid:
                        nproc = [np.random.randint(low, high + 1) for low, high in ranges]
                        if (sum(nproc) >= MIN_NPROC) and (sum(nproc) <= MAX_NPROC):
                            X_sample[i] = nproc
                            valid = True
                # print("X_sample shape:", X_sample.shape)
                X_sample_scaled = scaler.transform(X_sample)
                # Predict all targets and compute weighted sum
                y_samples = {target: predictors[target].predict(X_sample_scaled) for target in TARGET_VARIABLES}  # Scaled predictions
                objective = sum(WEIGHTS[target] * y_samples[target] for target in TARGET_VARIABLES)  # Use scaled predictions
                # Get top 5 configurations
                best_indices = np.argsort(objective)[:5]
                optimal_nproc = X_sample[best_indices]
                optimal_pred = {target: y_samples[target][best_indices] for target in TARGET_VARIABLES}  # Scaled predictions
                nproc_sum = np.sum(optimal_nproc, axis=1)

            case _:
                raise ValueError(f"Unsupported optimization method: {OPTIMIZATION_METHOD}")
        
        # Store optimal in metrics
        for mem in range(5):
            for i, (nproc, component) in enumerate(zip(optimal_nproc[mem], self.component_names)):
                # print(int(nproc), component)
                self.metrics[self.ni][mem]["components"][component]["nproc"] = int(nproc)

        # Print results
        print(f"\n{PREDICTOR} with {OPTIMIZATION_METHOD}")
        print("\nTop 5 Optimal nproc Configurations:")
        for i, (nproc, total) in enumerate(zip(optimal_nproc, nproc_sum), 1):
            preds = {target: float(y_scalers[target].inverse_transform(optimal_pred[target][i-1].reshape(-1, 1))[0, 0]) for target in TARGET_VARIABLES}
            preds_scaled = {target: float(optimal_pred[target][i-1]) for target in TARGET_VARIABLES} # Print without inverse transform
            print(f"Config {i}: nproc=[{nproc[0]}, {nproc[1]}, {nproc[2]}], sum={total} (≤ {MAX_NPROC}), "
                f"cpl_cost={preds['cpl_cost']:.3f}, chsy={preds['chsy']:.3f}, sypd={preds['sypd']:.3f}, f*_scaled={sum(preds_scaled[target] * WEIGHTS[target] for target in TARGET_VARIABLES):.6f}, f*={sum(preds[target] * WEIGHTS[target] for target in TARGET_VARIABLES):.3f}")
        
        return True